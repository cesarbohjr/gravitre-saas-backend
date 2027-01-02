"""Analyze my business: what the connected apps' own records say about each part of the company.

Works only on records already read (``business_assessment_reads``). No model, no estimates, no overall score.
A figure covers one app: two CRMs are compared, never added. What wasn't read is named, never counted as zero.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Any

WINDOW_DAYS = 30
AREAS = {
    "sales": "Sales", "finance": "Finance", "marketing": "Marketing", "customers": "Customer service",
    "operations": "Operations", "engineering": "Engineering and IT", "people": "People",
}
MAX_RECORDS_SHOWN = 5
MIN_FOR_A_TREND = 5  # Fewer than this in both periods is chance, not a trend.
MIN_CHANGE = 0.2


@dataclass
class Reading:
    """One app's records of one kind. ``rows`` is None when they couldn't be read."""
    app: str
    label: str
    area: str
    kind: str
    rows: list[dict[str, Any]] | None
    complete: bool = True
    reason: str | None = None
    read_at: str | None = None
    newest_first: bool = False
    old_open_known: bool = True
    connector: str | list[str] | None = None  # For messages, every account they came from, or "app:hubspot" when only the app is known.

    @property
    def whole(self) -> bool:
        return self.complete and self.old_open_known


@dataclass
class _Work:
    now: datetime
    metrics: list[dict[str, Any]] = field(default_factory=list)
    findings: list[dict[str, Any]] = field(default_factory=list)

    def metric(self, r: Reading, key: str, label: str, value: float | None, unit: str, meaning: str, *,
               before: float | None = None, good: str | None = None, currency: str | None = None,
               period: str = f"Last {WINDOW_DAYS} days", sample: int | None = None, part: bool = False) -> dict[str, Any]:
        """``good`` is the direction that is good for the business, or None when it's neither."""
        before = before if r.complete else None
        change = None
        enough = sample is None or sample >= MIN_FOR_A_TREND
        if value is not None and before and enough:
            change = round((value - before) / abs(before), 3)
        moved = None if change is None else "steady" if abs(change) < MIN_CHANGE else "up" if change > 0 else "down"
        row = {
            "id": f"{r.app}:{key}", "key": key, "area": r.area, "label": label, "value": value, "unit": unit,
            "currency": currency, "period": period, "before": before, "change": change, "direction": moved,
            "better": None if moved in (None, "steady") or good is None else moved == good,
            "meaning": meaning, "source": r.label, "app": r.app, "records_read": len(r.rows or []),
            "confidence": "measured" if r.complete and not part else "partial", "as_of": r.read_at,
        }
        self.metrics.append(row)
        return row

    def finding(self, r: Reading, key: str, kind: str, title: str, detail: str, why: str, *, metrics: list[dict[str, Any]],
                records: list[dict[str, Any]] | None = None, urgency: int = 1, size: float | None = None,
                basis: str = "observed", goal: dict[str, Any] | None = None, areas: list[str] | None = None,
                sources: list[str] | None = None, part: bool = False, short: str | None = None, chart: dict[str, Any] | None = None,
                noun: str = "record", many: str | None = None, order: str | None = None, names: bool = False) -> None:
        records = records or []
        self.findings.append({
            "id": f"{r.app}:{key}", "area": r.area, "areas": areas or [r.area], "kind": kind, "title": title, "detail": detail,
            "why": why, "basis": basis, "urgency": urgency, "size": size, "goal": goal, "short": short or title, "chart": chart, "names": names,
            "metrics": [m["id"] for m in metrics],
            "records": [{k: row.get(k) for k in ("id", "name", "value", "date", "when", "href") if row.get(k) is not None and (k != "href" or _safe_link(row[k]))}
                        for row in records[:MAX_RECORDS_SHOWN]],
            "record_count": len(records), "records_label": count(len(records), noun, many), "records_order": order, "sources": sources or [r.label],
            "confidence": "measured" if r.complete and not part else "partial",
        })


def _safe_link(value: Any) -> bool:
    """A record's link is the app's own text, so only a secure page or one of this workspace's runs is kept."""
    return bool(re.fullmatch(r"https://[^\s\"'<>\\]+|/runs/[\w-]+", str(value)))


def moment(value: Any) -> datetime | None:
    if isinstance(value, bool) or value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)) or str(value).isdigit():
            number = float(value)
            return datetime.fromtimestamp(number / 1000 if number > 1e11 else number, tz=timezone.utc)
        when = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00").replace("+0000", "+00:00"))
    except (ValueError, OverflowError, OSError):
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def number(value: Any) -> float | None:
    if isinstance(value, bool) or value in (None, ""):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def money(value: float, currency: str | None) -> str:
    """A few currencies by their sign, the rest by their name after the number. An app that named none gets a plain number."""
    places = 2 if 0 < abs(value) < 1 else 0  # Forty cents isn't nothing.
    sign = {"USD": "$", "EUR": "€", "GBP": "£"}.get(currency or "")
    return f"{'-' if value < 0 else ''}{sign}{abs(value):,.{places}f}" if sign else f"{value:,.{places}f} {currency or ''}".strip()


def count(n: int, one: str, many: str | None = None) -> str:
    return f"{n:,} {one if n == 1 else many or one + 's'}"


def _periods(rows: list[dict[str, Any]], key: str, now: datetime) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    start, earlier = now - timedelta(days=WINDOW_DAYS), now - timedelta(days=2 * WINDOW_DAYS)
    this = [r for r in rows if r.get(key) and start < r[key] <= now]
    return this, [r for r in rows if r.get(key) and earlier < r[key] <= start]


def _covers(r: Reading, key: str, now: datetime) -> bool:
    """Whether the last period can be counted. A list that stopped early can't, unless it began with the newest and got that far."""
    if r.complete:
        return True
    dates = [x[key] for x in r.rows or [] if x.get(key)]
    return r.newest_first and bool(dates) and min(dates) <= now - timedelta(days=WINDOW_DAYS)


def _past(due: datetime | None, now: datetime) -> bool:
    """A day is over before something due that day is late."""
    return due is not None and due.date() < now.date()


def _main_currency(rows: list[dict[str, Any]]) -> tuple[str | None, list[dict[str, Any]], int]:
    """The currency with the most records, its rows, and how many rows are in others. Nothing is converted."""
    seen = Counter(r["currency"] for r in rows if r.get("amount") is not None and r.get("currency") is not None)
    if not seen:
        return None, [], 0
    currency = sorted(seen, key=lambda c: (-seen[c], c))[0]
    return currency, [r for r in rows if r.get("currency") == currency and r.get("amount") is not None], sum(seen.values()) - seen[currency]


def _total(rows: list[dict[str, Any]]) -> float:
    return round(sum(r["amount"] for r in rows), 2)


_WHEN = {"due": "Due", "created": "From", "closed": "Closed"}


def _day(when: datetime, now: datetime) -> str:
    """December 8, with its year only when that could be mistaken."""
    return f"{when:%B} {when.day}" + ("" if abs((now - when).days) < 180 else f", {when.year}")


def _shown(rows: list[dict[str, Any]], *, value: str | None = None, date: str = "due") -> list[dict[str, Any]]:
    return [{"id": r.get("id"), "name": r.get("name"), "href": r.get("href"),
             "value": money(r["amount"], r.get("currency")) if value == "amount" and r.get("amount") is not None else None,
             "date": r[date].date().isoformat() if r.get(date) else None, "when": _WHEN[date] if r.get(date) else None} for r in rows]


def _share(part: float, whole: float, of: str, labels: tuple[str, str], *, unit: str = "count", currency: str | None = None) -> dict[str, Any] | None:
    """Part of a whole, both already in the briefing's figures, for the page to draw."""
    return {"kind": "share", "part": part, "whole": whole, "of": of, "part_label": labels[0], "rest_label": labels[1], "unit": unit, "currency": currency} if 0 < part <= whole else None


def _compare(rows: list[tuple[str, float]], *, unit: str = "count", currency: str | None = None, over_time: bool = False) -> dict[str, Any] | None:
    if any(v < 0 for _, v in rows) or not any(v for _, v in rows):
        return None
    return {"kind": "compare", "rows": [{"label": label, "value": v} for label, v in rows], "unit": unit, "currency": currency, "change": over_time}


def _unadded(n: int, what: str) -> str:
    return f" Left out: {count(n, what)} without an amount or in other currencies, so it isn't compared with the days before." if n else ""


def _deals(w: _Work, r: Reading) -> None:
    rows = r.rows or []
    open_rows = [d for d in rows if d["state"] == "open"]
    currency, priced, elsewhere = _main_currency(open_rows)
    unpriced = sum(d.get("amount") is None for d in open_rows)
    left_out = "; ".join(t for t in (f"{unpriced} without an amount" if unpriced else "", f"{elsewhere} in other currencies" if elsewhere else "") if t)
    pipeline = w.metric(r, "open_pipeline", "Open deals", _total(priced) if priced else (None if open_rows else 0.0), "money",
             "The amounts of deals still open, as recorded in the app." + (f" Left out: {left_out}." if left_out else ""),
             currency=currency, period="Now")
    late = sorted((d for d in open_rows if _past(d.get("due"), w.now)), key=lambda d: -(d.get("amount") or 0))
    if late:
        counted = [d for d in priced if _past(d.get("due"), w.now)]
        value = _total(counted)
        m = w.metric(r, "late_deals", "Deals past their close date", value, "money", "Open deals whose close date has gone by.",
                     currency=currency, period="Now")
        w.finding(r, "late_deals", "risk", f"{count(len(late), 'open deal')} {'is past its' if len(late) == 1 else 'are past their'} close date",
                  (f"{money(value, currency)} of {money(_total(priced), currency)} in open deals." if counted else "None has an amount.")
                  + (f" {len(late) - len(counted)} without an amount or in another currency {'is' if len(late) - len(counted) == 1 else 'are'} counted but not added up." if counted and len(late) > len(counted) else ""),
                  "A forecast that counts them is too high until each one is updated or closed.",
                  metrics=[m, pipeline], records=_shown(late, value="amount"), urgency=2, size=value / (_total(priced) or 1), short="late deals", noun="deal", order="Largest first",
                  chart=_share(value, _total(priced), "in open deals", ("Past the close date", "The other open deals"), unit="money", currency=currency) if counted
                  else _share(len(late), len(open_rows), "open deals", ("Past the close date", "The other open deals")),
                  goal={"text": f"Update or close the {count(len(late), 'open deal')} past the close date in {r.label}",
                        "metric": "Open deals past their close date", "baseline": len(late), "target": 0, "unit": "deals", "days": WINDOW_DAYS, "needs": [r.label]})
    won, won_before = ([d for d in p if d["state"] == "won"] for p in _periods(rows, "closed", w.now))
    lost, lost_before = ([d for d in p if d["state"] == "lost"] for p in _periods(rows, "closed", w.now))
    closed = [*won, *won_before]
    currency, priced_won, _ = _main_currency(closed)
    unadded = len(closed) - len(priced_won)
    if closed and currency is not None and _covers(r, "closed", w.now):
        now_ids = {id(d) for d in won}
        this, before = (_total([d for d in priced_won if (id(d) in now_ids) is keep]) for keep in (True, False))
        m = w.metric(r, "won", "Won", this, "money", "The amounts of deals marked won." + _unadded(unadded, "deal"), before=None if unadded else before, good="up", currency=currency, sample=max(len(won), len(won_before)))
        _moved(w, r, m, f"You won {{by}}less than the {WINDOW_DAYS} days before", f"You won {{by}}more than the {WINDOW_DAYS} days before",
               "Fewer wins now usually show in revenue later.", whole_title=True, short="fewer deals won", noun="deal", order="Largest first", goal=_back(r, "the amount won", this, before, currency), records=[_shown(sorted((d for d in priced_won if (id(d) in now_ids) is keep), key=lambda d: -d["amount"]), value="amount", date="closed") for keep in (True, False)])
    decided, decided_before = len(won) + len(lost), len(won_before) + len(lost_before)
    if decided >= MIN_FOR_A_TREND and _covers(r, "closed", w.now):
        rate = round(len(won) / decided, 3)
        w.metric(r, "win_rate", "Deals won of those decided", rate, "share", f"{len(won)} won and {len(lost)} lost.",
                 before=round(len(won_before) / decided_before, 3) if decided_before >= MIN_FOR_A_TREND else None, good="up")


def _invoices(w: _Work, r: Reading) -> None:
    rows = r.rows or []
    unpaid_all = [i for i in rows if i["state"] == "open" and (i.get("amount") or 0) > 0]
    currency, unpaid, elsewhere = _main_currency(unpaid_all)
    total = _total(unpaid) if unpaid else 0.0
    owed = w.metric(r, "unpaid", "Unpaid invoices", total, "money", "What customers still owe on sent invoices."
             + (f" Left out: {elsewhere} in other currencies." if elsewhere else ""), currency=currency, period="Now")
    currency, late, others = _main_currency([i for i in unpaid_all if _past(i.get("due"), w.now)])  # May differ from most unpaid ones.
    overdue, unpaid = sorted(late, key=lambda i: -i["amount"]), [i for i in unpaid_all if i.get("currency") == currency]
    total = _total(unpaid) if unpaid else 0.0
    if overdue:
        value = _total(overdue)
        m = w.metric(r, "overdue", "Overdue invoices", value, "money", "Unpaid invoices whose due date has gone by.", currency=currency, period="Now")
        oldest = min(i["due"] for i in overdue)
        w.finding(r, "overdue", "risk", f"{money(value, currency)} is overdue",
                  f"{count(len(overdue), 'invoice')} of {len(unpaid)} unpaid. The oldest was due {_day(oldest, w.now)}."
                  + (f" {others} more in other currencies {'is' if others == 1 else 'are'} overdue too." if others else ""),
                  "This is money already earned. Collecting it needs no new sale.", metrics=[m, *([owed] if owed["currency"] == currency else [])], records=_shown(overdue, value="amount"), short="overdue invoices", noun="invoice", order="Largest first",
                  chart=_share(value, total, "still unpaid", ("Overdue", "Unpaid, not overdue"), unit="money", currency=currency),
                  urgency=3 if (w.now - oldest).days > 60 else 2, size=value / (total or 1),
                  goal={"text": f"Collect the {money(value, currency)} overdue in {r.label}", "metric": "Overdue invoices", "baseline": value, "target": 0,
                        "unit": currency, "days": WINDOW_DAYS, "needs": [r.label]})
    this, before = _periods(rows, "created", w.now)
    currency, billed, unadded = _main_currency([*this, *before])
    if billed and _covers(r, "created", w.now):
        now_ids = {id(i) for i in this}
        mine = sum(id(i) in now_ids for i in billed)
        sums = [round(sum(i["total"] for i in billed if (id(i) in now_ids) is keep), 2) for keep in (True, False)]
        m = w.metric(r, "billed", "Invoiced", sums[0], "money", "The total of invoices sent." + _unadded(unadded, "invoice"), before=None if unadded else sums[1], good="up", currency=currency, sample=max(mine, len(billed) - mine))
        _moved(w, r, m, f"billed less than the {WINDOW_DAYS} days before", f"billed more than the {WINDOW_DAYS} days before", "Billing leads the cash that comes in.", short="lower billing", noun="invoice", order="Largest first", goal=_back(r, "the amount invoiced", *sums, currency),
               records=[_shown(sorted(({**i, "amount": i["total"]} for i in billed if (id(i) in now_ids) is keep), key=lambda i: -i["amount"]), value="amount", date="created") for keep in (True, False)])


def _tickets(w: _Work, r: Reading) -> None:
    rows = r.rows or []
    who = "customers" if r.area == "customers" else "staff"
    this, before = _periods(rows, "created", w.now)
    new = w.metric(r, "new_tickets", "New tickets", len(this), "count", "Tickets created.", before=len(before), good="down",
                   sample=max(len(this), len(before))) if _covers(r, "created", w.now) else None
    _moved(w, r, new, f"More {who} are asking for help", f"Fewer {who} are asking for help",
           "A rise this size takes time from everything else the team does.", whole_title=True, short="rising tickets", noun="ticket", order="Newest first",
           records=[_shown(sorted(x, key=lambda t: t["created"], reverse=True), date="created") for x in (this, before)],
           goal=_back(r, "new tickets", len(this), len(before), "tickets"))
    waiting = sorted((t for t in rows if t["state"] == "open" and t.get("created") and (w.now - t["created"]).days > 7), key=lambda t: t["created"])
    opened = [t for t in rows if t["state"] == "open"]
    part = not r.old_open_known
    only = f" Only those changed in the last {2 * WINDOW_DAYS} days count." if part else ""
    still = w.metric(r, "open_tickets", "Open tickets", len(opened), "count", f"Tickets not solved yet.{only}", period="Now", part=part)
    if len(waiting) >= 3:
        m = w.metric(r, "waiting_tickets", "Open for over a week", len(waiting), "count", f"Open tickets created more than 7 days ago.{only}", period="Now", part=part)
        w.finding(r, "waiting_tickets", "risk", f"{count(len(waiting), 'ticket')} open for over a week",
                  f"That's {len(waiting)} of {len(opened)} open. The oldest is from {_day(waiting[0]['created'], w.now)}.{only}",
                  "Long waits are where people give up or complain.", metrics=[m, still], records=_shown(waiting, date="created"), urgency=2, part=part,
                  short="tickets left waiting", noun="ticket", order="Oldest first", chart=_share(len(waiting), len(opened), "open tickets", ("Over a week", "Newer")),
                  size=len(waiting) / len(opened),
                  goal={"text": f"Answer or solve the {count(len(waiting), 'ticket')} open for over a week in {r.label}", "metric": "Tickets open for over a week", "baseline": len(waiting),
                        "target": 0, "unit": "tickets", "days": WINDOW_DAYS, "needs": [r.label]})
    subjects = Counter(_topic(t.get("name")) for t in this)
    topic, times = next(((t, n) for t, n in subjects.most_common() if t), ("", 0))
    if times >= 3 and times / len(this) >= 0.25:
        same = [t for t in this if _topic(t.get("name")) == topic]
        seen = new or w.metric(r, "new_tickets_read", "New tickets read", len(this), "count", "New tickets among the ones that were read. There may be more.", part=True)
        w.finding(r, "same_subject", "opportunity", f"{'' if new else 'At least '}{times} new tickets are about the same thing", f"Their subjects read like “{same[0]['name']}”.",
                  "Fixing the cause once saves answering it each time.", metrics=[seen], records=_shown(same, date="created"), size=times / len(this),
                  short="repeat tickets", noun="ticket", chart=_share(times, len(this), "new tickets" if new else "new tickets read", ("About this", "About other things")),
                  goal={"text": f"Find what is behind the {times} tickets about the same thing in {r.label}", "metric": f"Tickets like “{same[0]['name']}” in {WINDOW_DAYS} days", "baseline": times, "target": 0,
                        "unit": "tickets", "days": WINDOW_DAYS, "needs": [r.label]})


def _topic(text: Any) -> str:
    return " ".join(w for w in re.findall(r"[^\W\d_]+", str(text or "").lower()) if w not in {"re", "fw", "fwd", "the", "a", "my"})


def _incidents(w: _Work, r: Reading) -> None:
    if not _covers(r, "created", w.now):
        return
    rows = r.rows or []
    this, before = _periods(rows, "created", w.now)
    m = w.metric(r, "incidents", "Incidents", len(this), "count", "Incidents opened.", before=len(before), good="down", sample=max(len(this), len(before)))
    _moved(w, r, m, "More incidents than before", "Fewer incidents than before", "Each one interrupts planned work.", whole_title=True, short="rising incidents", noun="incident", order="Newest first", goal=_back(r, "incidents", len(this), len(before), "incidents"),
           records=[_shown(sorted(x, key=lambda i: i["created"], reverse=True), date="created") for x in (this, before)])
    solved = [(i["closed"] - i["created"]).total_seconds() / 3600 for i in this if i.get("closed") and i["closed"] >= i["created"]]
    if len(solved) >= 3:
        w.metric(r, "time_to_resolve", "Usual time to resolve", round(median(solved), 1), "hours", f"The middle value of {len(solved)} resolved incidents.")
    places = Counter(i.get("where") for i in this if i.get("where"))
    where, times = places.most_common(1)[0] if places else ("", 0)
    if times >= 3:
        same = [i for i in this if i.get("where") == where]
        w.finding(r, "repeat_incidents", "risk", f"{where} had {times} incidents", f"That's {times} of {len(this)} in the last {WINDOW_DAYS} days.",
                  "Repeats in one place are worth one look at the cause. These records don't say what it is.", metrics=[m], records=_shown(same, date="created"), urgency=2, size=times / len(this),
                  short=f"incidents in {where}", noun="incident", chart=_share(times, len(this), "incidents", (str(where), "Everywhere else")),
                  goal={"text": f"Find and fix why {where} keeps having incidents", "metric": f"{where} incidents in {WINDOW_DAYS} days", "baseline": times, "target": 0, "unit": "incidents", "days": WINDOW_DAYS, "needs": [r.label]})


def _issues(w: _Work, r: Reading) -> None:
    if not _covers(r, "created", w.now):
        return
    rows = r.rows or []
    this, before = _periods(rows, "created", w.now)
    done, done_before = _periods(rows, "closed", w.now)
    made = w.metric(r, "issues_opened", "Issues opened", len(this), "count", "Issues created.", before=len(before), sample=max(len(this), len(before)))
    if not r.complete:  # The list is by when they were created, so some finished ones are in the part that wasn't read.
        return
    closed = w.metric(r, "issues_closed", "Issues finished", len(done), "count", "Issues finished, whenever they were created.", before=len(done_before), good="up",
                      sample=max(len(done), len(done_before)))
    if len(this) >= MIN_FOR_A_TREND and len(this) >= 1.5 * max(len(done), 1):
        w.finding(r, "backlog_grows", "risk", "More work is opened than finished", f"{len(this)} opened and {len(done)} finished in the last {WINDOW_DAYS} days.",
                  "If it goes on, the wait for each request gets longer.", metrics=[made, closed], size=(len(this) - len(done)) / len(this),
                  short="a growing backlog", noun="open issue", order="Oldest first", chart=_compare([("Opened", len(this)), ("Finished", len(done))]),
                  records=_shown(sorted((i for i in this if not i.get("closed")), key=lambda i: i["created"]), date="created"),
                  goal={"text": f"Finish as many issues in {r.label} as are opened", "metric": f"Issues finished in {WINDOW_DAYS} days", "baseline": len(done), "target": len(this), "unit": "issues", "days": WINDOW_DAYS, "needs": [r.label]})


def _ads(w: _Work, r: Reading) -> None:
    if not _covers(r, "day", w.now):
        return
    this, before = _periods(r.rows or [], "day", w.now)

    def total(rows: list[dict[str, Any]], key: str) -> float:
        return round(sum(x.get(key) or 0 for x in rows), 2)

    # One currency's money at a time, the one most was spent in. Clicks and conversions have none.
    spent: Counter[str] = Counter()
    for x in this or before:
        spent[x.get("currency") or ""] += x.get("amount") or 0
    currency = min(spent, key=lambda one: (-spent[one], one)) or None if spent else None
    other = sorted(one for one in {x.get("currency") or "" for x in [*this, *before]} if one != (currency or ""))
    if other:
        this, before = ([x for x in rows if (x.get("currency") or "") == (currency or "")] for rows in (this, before))
    spend = w.metric(r, "ad_spend", "Ad spend", total(this, "amount"), "money", "What the campaigns cost." + (f" Left out: what was spent in {_listed([o or 'no named currency' for o in other])}." if other else ""), before=total(before, "amount") or None, currency=currency)
    by_money, (this, before) = this, _periods(r.rows or [], "day", w.now)
    clicks = w.metric(r, "clicks", "Clicks", total(this, "clicks"), "count", "Clicks on ads.", before=total(before, "clicks") or None, good="up", sample=int(max(total(this, "clicks"), total(before, "clicks"))))
    wins = w.metric(r, "conversions", "Conversions", total(this, "conversions"), "count", "Conversions as the ad platform counts them.", before=total(before, "conversions") or None,
                    good="up", sample=int(max(total(this, "conversions"), total(before, "conversions"))))
    by_campaign = []
    for name in sorted({x["name"] for x in by_money if x.get("name")}):
        mine = [x for x in by_money if x.get("name") == name]
        if total(mine, "amount") > 0 and total(mine, "conversions") == 0:
            by_campaign.append({"id": mine[0].get("id"), "name": name, "amount": total(mine, "amount"), "currency": currency})
    by_campaign.sort(key=lambda c: -c["amount"])
    if by_campaign and spend["value"]:
        wasted = _total(by_campaign)
        w.finding(r, "no_conversions", "risk", f"{count(len(by_campaign), 'campaign')} spent money without a conversion",
                  f"{money(wasted, currency)} of {money(spend['value'], currency)} in the last {WINDOW_DAYS} days.",
                  "Either the money isn't working or conversions aren't being counted there. Check which before cutting it.",
                  metrics=[spend, wins], records=_shown(by_campaign, value="amount"), urgency=2, size=wasted / spend["value"],
                  short="ad spend without a conversion", noun="campaign", order="Largest first", chart=_share(wasted, spend["value"], "spent", ("Without a conversion", "The other campaigns"), unit="money", currency=currency),
                  goal={"text": f"Get a conversion from, or stop, the {count(len(by_campaign), 'campaign')} without one in {r.label}", "metric": "Ad spend without a conversion", "baseline": wasted, "target": 0,
                        "unit": currency, "days": WINDOW_DAYS, "needs": [r.label]})
    if clicks["better"] and wins["better"] is False:
        each = {x["name"]: x.get("id") for x in [*before, *this] if x.get("name")}
        campaigns = [{"id": i, "name": name, **{k: total([x for x in rows if x.get("name") == name], "conversions") for k, rows in (("now", this), ("before", before))}} for name, i in each.items()]
        fell = sorted((c for c in campaigns if c["now"] < c["before"]), key=lambda c: (c["now"] - c["before"], c["name"]))
        w.finding(r, "clicks_not_conversions", "conflict", "Clicks are up but conversions are down",
                  f"Clicks went from {clicks['before']:,.0f} to {clicks['value']:,.0f}, conversions from {wins['before']:,.0f} to {wins['value']:,.0f}.",
                  "More interest isn't turning into results. These records don't show why.", metrics=[clicks, wins], urgency=2, size=abs(wins["change"]),
                  goal=_back(r, "conversions", wins["value"], wins["before"], "conversions"), short="clicks that don't convert", noun="campaign", order="Largest drop first",
                  chart=_compare([(f"Conversions, last {WINDOW_DAYS} days", wins["value"]), (f"Conversions, {WINDOW_DAYS} days before", wins["before"])]),
                  records=_shown([{**c, "name": f"{c['name']}: {c['before']:,.0f} to {c['now']:,.0f} conversions"} for c in fell]))


def _runs(w: _Work, r: Reading) -> None:
    if not _covers(r, "created", w.now):
        return
    this, before = _periods(r.rows or [], "created", w.now)

    def failed(rows: list[dict[str, Any]]) -> tuple[int, int]:
        ended = [x for x in rows if x["state"] in {"done", "failed"}]
        return sum(x["state"] == "failed" for x in ended), len(ended)

    (bad, ended), (bad_before, ended_before) = failed(this), failed(before)
    if not ended:
        return
    m = w.metric(r, "failed_runs", "Workflow runs that failed", round(bad / ended, 3), "share", f"{bad} of {count(ended, 'finished run')}.",
                 before=round(bad_before / ended_before, 3) if ended_before >= MIN_FOR_A_TREND else None, good="down", sample=ended)
    if ended >= MIN_FOR_A_TREND and bad >= 3 and bad / ended >= 0.1:
        rows = [x for x in this if x["state"] == "failed"]
        name, times = Counter(x["name"] for x in rows).most_common(1)[0]
        w.finding(r, "failed_runs", "risk", f"{count(bad, 'workflow run')} failed", f"That's {bad} of {ended}. “{name}” failed {count(times, 'time')}.",
                  "Work people expect to be done automatically wasn't.", metrics=[m], records=_shown(rows, date="created"), urgency=2, size=bad / ended,
                  short="failed workflow runs", noun="run", order="Newest first", chart=_share(bad, ended, "finished runs", ("Failed", "Finished well")),
                  goal={"text": f"Find out why “{name}” fails and fix it", "metric": f"{name} failed runs in {WINDOW_DAYS} days", "baseline": times, "target": 0, "unit": "failed runs", "days": WINDOW_DAYS, "needs": []})


def _jobs(w: _Work, r: Reading) -> None:
    """Open roles only. No applicant or employee is read into the briefing."""
    opened = [j for j in r.rows or [] if j["state"] == "open"]
    m = w.metric(r, "open_roles", "Open roles", len(opened), "count", "Jobs open for hiring.", period="Now")
    old = sorted((j for j in opened if j.get("created") and (w.now - j["created"]).days > 90), key=lambda j: j["created"])
    if old:
        w.finding(r, "old_roles", "risk", f"{count(len(old), 'role')} open for over 90 days", f"That's {len(old)} of {len(opened)} open roles.",
                  "The work waits, or someone else is covering it.", metrics=[m], records=_shown(old, date="created"), size=len(old) / len(opened),
                  short="roles open too long", noun="role", order="Oldest first", chart=_share(len(old), len(opened), "open roles", ("Over 90 days", "Newer")),
                  goal={"text": f"Fill or close the {count(len(old), 'role')} open for over 90 days in {r.label}", "metric": "Roles open for over 90 days", "baseline": len(old), "target": 0,
                        "unit": "roles", "days": WINDOW_DAYS, "needs": [r.label]})


def _moods(w: _Work, r: Reading) -> None:
    """What customers wrote, already read and scored when it came in. Never about staff."""
    from app.services.entity_observations import trend

    if not r.complete:  # The half that wasn't read, or doesn't say whose it is, could turn the trend around.
        return
    for name, label in (("sentiment", "How customers sound"), ("support_friction", "Trouble customers describe")):
        t = trend(r.rows or [], dimension=name, now=w.now, window_days=WINDOW_DAYS)
        if t["direction"] == "insufficient_evidence":
            continue
        m = w.metric(r, name, label, t["latest_mean"], "score", f"From {count(t['observations'], 'customer message')}, −1 worst to 1 best. Only messages Gravitre has read count.")
        m["direction"] = {"rising": "up", "falling": "down"}.get(t["direction"], "steady")
        m["better"] = None if m["direction"] == "steady" else m["direction"] == "up"
        if m["better"] is False:
            quotes = sorted((o for o in r.rows or [] if o.get("dimension") == name and o.get("status") != "retracted" and (moment(o.get("observed_at")) or w.now) > w.now - timedelta(days=WINDOW_DAYS)),
                            key=lambda o: o.get("score", 0))
            w.finding(r, name, "risk", "Customers sound less happy" if name == "sentiment" else "Customers describe more trouble",
                      f"Across {count(t['observations'], 'message')} in the last {WINDOW_DAYS} days.",
                      "People often say so before they leave. It's a reason to ask, not proof they will.", metrics=[m], urgency=2, size=abs(t["delta"]),
                      short="how customers sound", noun="message", order="Least happy first" if name == "sentiment" else None,
                      records=[{"id": o.get("source_record_id"), "name": o.get("evidence_quote"), "date": str(o.get("observed_at"))[:10]} for o in quotes])


def _back(r: Reading, what: str, now: float, before: float, unit: str | None) -> dict[str, Any]:
    """A Goal to return to what the days before reached. Both numbers are the records' own."""
    there = money(before, unit) if unit is None or unit.isupper() or not unit else f"{before:,.0f}"
    name = what.removeprefix("the ")
    return {"text": f"Bring {what} in {r.label} back to {there}", "metric": f"{name[0].upper()}{name[1:]} in {WINDOW_DAYS} days", "baseline": now, "target": before,
            "unit": unit, "days": WINDOW_DAYS, "needs": [r.label]}


def _moved(w: _Work, r: Reading, m: dict[str, Any] | None, worse: str, better: str, why: str, *, records: list[list[dict[str, Any]]],
           short: str, noun: str, order: str, goal: dict[str, Any] | None = None, whole_title: bool = False) -> None:
    """``records`` are this period's and the one before. When this one has none, the earlier ones show what it's compared with."""
    if m is None or m["better"] is None:
        return
    these = records[0] or [{**x, "name": f"In the days before: {x['name'] or 'no name'}"} for x in records[1]]
    shown = (lambda v: money(v, m["currency"])) if m["unit"] == "money" else (lambda v: f"{v:,.0f}")
    title = (better if m["better"] else worse).replace("{by}", f"{abs(m['change']):.0%} " if m["before"] else "")
    w.finding(r, m["key"], "strength" if m["better"] else "risk", title if whole_title else f"{r.label}: {title}",
              f"{shown(m['value'])} in the last {WINDOW_DAYS} days, {shown(m['before'])} in the {WINDOW_DAYS} before.",
              "Worth knowing what made the difference." if m["better"] else why, metrics=[m], records=these, short=short, noun=noun, order=order,
              chart=_compare([(f"Last {WINDOW_DAYS} days", m["value"]), (f"{WINDOW_DAYS} days before", m["before"])], unit=m["unit"], currency=m["currency"], over_time=True),
              urgency=1 if m["better"] else 2, size=min(abs(m["change"]), 1.0), goal=None if m["better"] else goal)


_BY_KIND: dict[str, Callable[[_Work, Reading], None]] = {
    "deals": _deals, "invoices": _invoices, "tickets": _tickets, "incidents": _incidents, "issues": _issues, "ads": _ads,
    "runs": _runs, "jobs": _jobs, "moods": _moods,
    "subscriptions": lambda _w, _r: None,  # Read with the other apps, in ``renewals``.
    "orders": lambda _w, _r: None,  # In ``late_deliveries``.
}


def _company(name: Any) -> str:
    words = re.findall(r"\w+", str(name or "").lower())
    while words and words[-1] in {"inc", "llc", "ltd", "limited", "corp", "corporation", "co", "gmbh", "plc", "sa"}:
        words.pop()
    return " ".join(words)


def _side_by_side(a: Reading, ma: dict[str, Any], b: Reading, mb: dict[str, Any]) -> list[dict[str, Any]]:
    """The largest open records of each app in turn, each named with its app."""
    largest = [sorted((x for x in r.rows or [] if x["state"] == "open" and x.get("amount") is not None and x.get("currency") == m["currency"]), key=lambda x: -x["amount"]) for r, m in ((a, ma), (b, mb))]
    named = [[{**x, "name": f"{r.label}: {x['name'] or 'no name'}"} for x in rows] for r, rows in zip((a, b), largest)]
    return _shown([x for n in range(max(map(len, named))) for rows in named for x in rows[n:n + 1]], value="amount")


def _across(w: _Work, readings: list[Reading]) -> None:
    """What only shows when two apps are read together. Nothing here says one thing caused another."""
    by_kind: dict[str, list[Reading]] = {}
    for r in readings:
        if r.rows is not None:
            by_kind.setdefault(r.kind, []).append(r)
    metric = {m["id"]: m for m in w.metrics}
    for kind, key, what in (("deals", "open_pipeline", "open deals"), ("invoices", "unpaid", "unpaid invoices")):
        two = [(r, metric.get(f"{r.app}:{key}")) for r in by_kind.get(kind, []) if r.complete]
        two = [(r, m) for r, m in two if m and m["value"] is not None and m["currency"] is not None]
        vendors = [r.app.split("-")[0] for r in by_kind.get(kind, [])]
        if len(set(vendors)) < len(vendors):
            continue  # Two accounts of one app needn't hold the same records.
        for (a, ma), (b, mb) in zip(two, two[1:]):
            unsaid = [r.label for r, m in ((a, ma), (b, mb)) if not m["currency"]]  # An account with one currency often doesn't name it.
            if (unsaid or ma["currency"] == mb["currency"]) and abs(ma["value"] - mb["value"]) > 0.05 * max(ma["value"], mb["value"]):
                w.finding(a, f"{key}_differs", "conflict", f"{a.label} and {b.label} disagree on {what}",
                          f"{a.label} has {money(ma['value'], ma['currency'])}, {b.label} has {money(mb['value'], mb['currency'])}. They are shown apart, not added."
                          + (f" {' and '.join(unsaid)} didn't name a currency." if unsaid else ""),
                          "If both should hold the same records, one of them is out of date, and no total is safe to report until you know which.", metrics=[ma, mb], urgency=2,
                          records=_side_by_side(a, ma, b, mb), short=f"the {what} two apps disagree on", noun=what[:-1], order="The largest of each",
                          chart=_compare([(a.label, ma["value"]), (b.label, mb["value"])], unit="money", currency=ma["currency"] if not unsaid else ""),
                          size=abs(ma["value"] - mb["value"]) / max(ma["value"], mb["value"]), sources=[a.label, b.label])
    owed: dict[str, dict[str, Any]] = {}
    late = {r.label: metric.get(f"{r.app}:overdue") for r in by_kind.get("invoices", [])}
    for r in by_kind.get("invoices", []):
        for i in r.rows or []:
            if i["state"] == "open" and _past(i.get("due"), w.now) and _company(i.get("customer")):
                owed.setdefault(_company(i["customer"]), {**i, "label": r.label})
    for r in by_kind.get("deals", []):
        both = [d for d in r.rows or [] if d["state"] == "open" and _company(d.get("customer")) in owed]
        if both:
            names = sorted({str(d["customer"]) for d in both})
            other = sorted({owed[_company(d["customer"])]["label"] for d in both})
            w.finding(r, "owes_and_buys", "risk", f"{count(len(names), 'customer')} with an open deal also {'has' if len(names) == 1 else 'have'} an overdue invoice",
                      f"{', '.join(names[:3])}{' and others' if len(names) > 3 else ''}. Matched by company name.",
                      "Sales and finance may be talking to the same customer about different things.", urgency=2, size=0.5, short="customers who owe and buy", noun="deal",
                      metrics=[m for m in (metric.get(f"{r.app}:open_pipeline"), *(late[x] for x in other)) if m], records=_shown(both, value="amount"),
                      areas=["sales", "finance"], sources=[r.label, *other], names=True)
    unhappy = next((f for f in w.findings if f["id"].endswith((":sentiment", ":support_friction")) and f["kind"] == "risk"), None)
    tickets = [m for m in w.metrics if m["key"] == "new_tickets" and m["area"] == "customers" and m["direction"] == "steady"]
    if unhappy and tickets:
        r = next(x for x in by_kind["tickets"] if x.label == tickets[0]["source"])
        w.finding(r, "quiet_unhappiness", "conflict", "Customers sound less happy, but ticket numbers haven't moved",
                  f"{unhappy['title']} while new tickets stayed about the same.", "A steady ticket count can hide this. Read some of the messages.",
                  metrics=[tickets[0], *(metric[x] for x in unhappy["metrics"])], records=unhappy["records"], urgency=2, size=0.5, short="how customers sound", noun="message", sources=[*unhappy["sources"], tickets[0]["source"]])


_KIND_WEIGHT = {"risk": 2, "conflict": 2, "opportunity": 1, "strength": 0}


def _rank(f: dict[str, Any]) -> tuple[float, str]:
    """Urgency, how much of that area it touches, whether there is a clear next step, and how good the evidence is.

    Money isn't compared across areas.
    """
    return (-(2 * f["urgency"] + _KIND_WEIGHT[f["kind"]] + 2 * min(f["size"] or 0, 1) + (0.5 if f["goal"] else 0) + (1 if f["confidence"] == "measured" else 0)), f["id"])


def _why_here(f: dict[str, Any]) -> str:
    parts = [{1: "Not urgent", 2: "Worth acting on soon", 3: "Urgent"}[f["urgency"]]]
    if f["size"] is not None:
        parts.append("touches most of what was measured" if f["size"] >= 0.5 else "touches part of what was measured")
    parts.append("has a clear next step" if f["goal"] else "needs looking into first")
    parts.append("every record was read" if f["confidence"] == "measured" else "only some records were read")
    return ", ".join(parts) + "."


def _recommend(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for f in findings:
        if f["kind"] == "strength":
            continue
        goal = f["goal"]
        out.append({
            "id": f["id"], "area": f["area"], "title": goal["text"] if goal else f"Look into this: {f['title']}",
            "because": f"{f['title']}. {f['detail']}", "why_this_place": _why_here(f), "goal": goal, "finding_id": f["id"],
            "why_it_matters": f["why"], "advisory_only": True,
        })
    return out


SIGN_IN = "It needs to be signed in again."
_NOUNS = {"deals": "deal", "invoices": "invoice", "tickets": "ticket", "incidents": "incident", "issues": "issue", "runs": "workflow run", "jobs": "job", "moods": "message", "subscriptions": "subscription", "orders": "order"}


def _counted(r: Reading) -> str:
    """Ads come as one row per campaign and day, so the campaigns are counted."""
    return count(len({x.get("id") for x in r.rows or []}), "campaign") if r.kind == "ads" else count(len(r.rows or []), _NOUNS[r.kind])


def _coverage(readings: list[Reading], not_supported: list[str]) -> dict[str, Any]:
    areas = []
    for area, label in AREAS.items():
        mine = [r for r in readings if r.area == area]
        apps = [{"app": r.app, "label": r.label, "state": "couldnt_check" if r.rows is None else "checked" if r.whole else "partly",
                 "records": None if r.rows is None else len(r.rows), "counted": None if r.rows is None else _counted(r), "reason": r.reason, "sign_in": r.reason == SIGN_IN, "read_at": r.read_at, "connector": r.connector} for r in mine]
        states = {a["state"] for a in apps}
        state = "not_connected" if not apps else next(iter(states)) if len(states) == 1 else "partly"
        areas.append({"area": area, "label": label, "state": state, "apps": apps})
    return {"areas": areas, "connected_but_not_read": sorted(not_supported)}


def _listed(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _summary(findings: list[dict[str, Any]], coverage: dict[str, Any]) -> list[str]:
    checked = [a["label"] for a in coverage["areas"] if a["state"] in {"checked", "partly"}]
    failed = [x["label"] for a in coverage["areas"] for x in a["apps"] if x["state"] == "couldnt_check"]
    part = [x["label"] for a in coverage["areas"] for x in a["apps"] if x["state"] == "partly"]
    missing = [a["label"] for a in coverage["areas"] if a["state"] == "not_connected"]
    if not checked:
        return ["Nothing could be checked just now." if failed else "No connected app has records this can read yet.",
                *([f"Couldn't read {_listed(failed)}."] if failed else [])]
    out = [f"{f['title']}. {f['detail']}" for f in findings if f["kind"] != "strength"][:3]
    if not out:
        out = [f"Nothing stood out in {_listed(checked)}. That covers only what was read."]
    good = [f["title"] for f in findings if f["kind"] == "strength"]
    if good:
        out.append(f"Going well: {good[0]}.")
    if failed:
        out.append(f"Couldn't read {_listed(failed)}, so this is incomplete.")
    if part:
        out.append(f"Only part of {_listed(part)} was read.")
    if missing:
        out.append(f"Nothing is connected for {_listed(missing)}.")
    return out


_CAMPAIGN_TITLES = {
    "spend_without_sales": "{name} costs much more for each opportunity than your other campaigns",
    "conversions_without_sales": "{name} looks fine in {ads}, but brings fewer opportunities for the money",
    "recent_fall": "{name} converts far fewer of its clicks since last week",
    "weaker_deals": "{name}'s deals look less likely to hold",
    "partner_growth": "More opportunities are coming without ads",
}


def _campaigns(w: _Work, readings: list[Reading], compared: dict[str, Any]) -> None:
    """What ``marketing_to_sales`` found, as findings like any other. A budget move is only a goal to approve, never done here."""
    ads, crm = (next(r for r in readings if r.kind == kind) for kind in ("ads", "deals"))
    spend = [m for m in w.metrics if m["id"] == f"{ads.app}:ad_spend"]
    named = {c["id"]: c["name"] for c in compared["campaigns"]}
    deals = {d["id"]: d for d in crm.rows or []}
    move = next((o["moves"][0] for o in compared["options"] if o["kind"] == "move_budget"), None) if compared["first"] == "move_budget" else None
    said = Counter(f["relationship"] for f in compared["findings"])
    told = False
    for f in compared["findings"]:
        if f["relationship"] not in _CAMPAIGN_TITLES:
            continue
        mine = bool(move) and move["from"] == f["campaign"] and not told
        told = told or mine
        goal = compared["goal"]
        name = named.get(f["campaign"]) or "A campaign"
        w.finding(ads, f["relationship"] + (f":{f['campaign']}" if said[f["relationship"]] > 1 else ""), "opportunity" if f["relationship"] == "partner_growth" else "risk",
                  _CAMPAIGN_TITLES[f["relationship"]].format(name=name, ads=ads.label), f["text"],
                  (f"Moving {money(move['amount'], move['currency'])} of its budget to {named[move['to']]} keeps the total the same. " + ("The goal assumes the fall lasts. " if any(x["relationship"] == "recent_fall" and x["campaign"] == move["from"] for x in compared["findings"]) else "") + "You can also leave it, and nothing moves unless you approve it. " if mine and move else "")
                  + "These things happened together. That doesn't show that one led to the other.",
                  metrics=spend, records=_shown(sorted((deals[i] for i in f["records"] if i in deals), key=lambda d: -(d.get("amount") or 0)), value="amount", date="created"),
                  urgency=2, basis=f["basis"], areas=f["areas"], sources=[ads.label, crm.label], noun="opportunity", many="opportunities", order="Largest first", size=None,
                  short="campaigns that bring few sales" if f["relationship"] != "partner_growth" else "opportunities that don't come from ads",
                  goal={"text": f"Get {goal['target']} opportunities in {goal['days']} days by moving {money(move['amount'], move['currency'])} from {name} to {named[move['to']]}", "metric": goal["metric"],
                        "baseline": goal["baseline"], "target": goal["target"], "unit": goal["unit"], "days": goal["days"], "needs": [ads.label, crm.label], "play": "marketing_to_sales_move_budget"} if mine and move and goal else None)


_NEXT_STEP = {
    "follow_up": "Someone could look at each one before its date. You can also write to them, or leave it.",
    "outreach": "You could write to them. Someone can also look at each one first, or you can leave it.",
    "escalate": "You can also have whoever looks after them do it, write to them, or leave it. Gravitre can't step in for you.",
    "no_change": "Earlier results here don't speak for stepping in, so leaving it comes first.",
}


def _renewals(w: _Work, readings: list[Reading], renewals: dict[str, Any]) -> None:
    """What ``renewals`` found, as figures and a finding like any other."""
    from app.services.renewals import pressing, reasons_told

    plans = [r for r in readings if r.kind == "subscriptions"]
    r, due, risky, last = plans[0], renewals["due"], [d for d in renewals["due"] if d["reasons"]], renewals["last"]
    part = not all(x.complete for x in plans)
    m = w.metric(r, "renewals_due", "Customers due to renew", len(due), "count", "Customers whose paid plan reaches its next renewal date. A customer with several plans counts once.",
                 period=f"Next {WINDOW_DAYS} days", part=part)
    if last:
        rest = [f"{last[k]} {words}" for k, words in (("ended", "ended since"), ("pending", "waiting for payment or its date"), ("unknown", "couldn't be told")) if last[k]]
        since, until = (_day(moment(last[k]), w.now) for k in ("from", "to"))  # type: ignore[arg-type]
        w.metric(r, "renewed", "Customers who renewed", round(last["renewed"] / last["total"], 3), "share",
                 f"{last['renewed']} of {last['total']} that were due{'. ' + ', '.join(rest) if rest else ''}. This doesn't say why.", period=f"{since} to {until}", part=part)
    if not risky:
        return
    ids = {i for d in risky for i in d["evidence"]}
    others = [x for x in readings if x.kind in ("invoices", "tickets") and x.area in ("finance", "customers") and any(row["id"] in ids for row in x.rows or [])]
    goal = renewals["goal"]
    until = _day(moment(due[-1]["due"]), w.now)  # type: ignore[arg-type]
    by_hand = next((o["advice_only"] for o in renewals["options"] if o["kind"] == renewals["first"]), False)
    written = " No app that could send it is connected, so Gravitre can't write to them for you." if renewals["first"] == "outreach" and by_hand else ""
    step_in = ""
    if renewals["first"] == "escalate" and (most := pressing(risky)):
        rest = f" and {len(most) - 3} more" if len(most) > 3 else ""
        step_in = f"Someone senior could step in for {', '.join(d['name'] for d in most[:3])}{rest}: a ticket has been open for over a week, and {'they are' if len(most) > 1 else 'the customer is'} also leaving or behind on a payment. "
    w.finding(r, "renewals_at_risk", "risk", f"{len(risky)} of {count(len(due), 'customer')} due to renew {'needs' if len(risky) == 1 else 'need'} a look",
              f"{_first_up(reasons_told(risky))}. The first is due {_day(moment(risky[0]['due']), w.now)}.",  # type: ignore[arg-type]
              step_in + _NEXT_STEP[renewals["first"]] + written + " These signs don't prove anyone will leave.", metrics=[m], urgency=3 if (moment(risky[0]["due"]) - w.now).days <= 7 else 2,  # type: ignore[operator]
              records=_shown([{**d, "due": moment(d["due"])} for d in risky], value="amount"), size=len(risky) / len(due), part=part, short="customers who may not renew", noun="customer", order="Soonest first",
              areas=["customers", "finance"] if any(x.area == "finance" for x in others) else None, sources=[*(x.label for x in plans), *(x.label for x in others)],
              chart=_share(len(risky), len(due), "customers due to renew", ("Need a look", "The others")),
              goal={"text": f"Renew {goal['target']} of the {count(goal['of'], 'customer')} due by {until}", "metric": goal["metric"], "baseline": goal["baseline"], "target": goal["target"],
                    "unit": goal["unit"], "days": goal["days"], "needs": [x.label for x in plans]} if goal else None)


def _deliveries(w: _Work, readings: list[Reading], deliveries: dict[str, Any]) -> None:
    """What ``late_deliveries`` found, as figures and a finding like any other."""
    from app.services.late_deliveries import next_step, reasons_told

    books = [r for r in readings if r.kind == "orders"]
    r, due, last = books[0], deliveries["due"], deliveries["last"]
    risky = [d for d in due if d["reasons"]]
    part = not all(x.complete for x in books)
    m = w.metric(r, "orders_due", "Orders to send", len(due), "count", "Confirmed orders with a promised date that haven't all left.", period=f"Up to {WINDOW_DAYS} days ahead", part=part)
    if last:
        rest = [f"{last[k]} {words}" for k, words in (("late", "late"), ("part", "sent only in part"), ("unknown", "couldn't be told")) if last[k]]
        also = f" {count(last['cancelled'], 'more was', 'more were')} cancelled." if last["cancelled"] else ""
        since, until = (_day(moment(last[k]), w.now) for k in ("from", "to"))  # type: ignore[arg-type]
        w.metric(r, "sent_in_time", "Orders that left in time", round(last["in_time"] / last["counted"], 3), "share",
                 f"{last['in_time']} of {last['counted']} that were due{'. ' + ', '.join(rest) if rest else ''}.{also} It doesn't say when they arrived.", period=f"{since} to {until}", part=part)
    if not risky:
        return
    goal = deliveries["goal"]
    w.finding(r, "orders_at_risk", "risk", f"{len(risky)} of {count(len(due), 'order')} to send {'is' if len(risky) == 1 else 'are'} late or may be",
              f"{_first_up(reasons_told(risky))}.", next_step(deliveries), metrics=[m], urgency=3 if any("past" in d["reasons"] for d in risky) else 2,
              records=_shown([{**d, "due": moment(d["due"])} for d in risky], value="amount"), size=len(risky) / len(due), part=part, short="orders that are late or may be", noun="order", order="Oldest promise first",
              sources=[x.label for x in books], chart=_share(len(risky), len(due), "orders to send", ("Late or may be", "The others")),
              goal={"text": f"Send the {count(goal['target'], 'order')} due in the next {WINDOW_DAYS} days in time", "metric": goal["metric"], "baseline": goal["baseline"], "target": goal["target"],
                    "unit": goal["unit"], "days": goal["days"], "needs": [x.label for x in books]} if goal else None)


def _first_up(text: str) -> str:
    return text[:1].upper() + text[1:]


def assess(readings: list[Reading], *, now: datetime, not_supported: list[str] | None = None, compared: dict[str, Any] | None = None, renewals: dict[str, Any] | None = None,
           deliveries: dict[str, Any] | None = None) -> dict[str, Any]:
    """``compared`` is what ``marketing_to_sales`` made of the same readings, where there was an ads app and a CRM to compare; ``renewals`` and ``deliveries`` what their modules made of them."""
    work = _Work(now)
    for r in readings:
        if r.rows is not None:
            _BY_KIND[r.kind](work, r)
    _across(work, readings)
    if compared and compared["state"] == "compared":
        _campaigns(work, readings, compared)
    if renewals and (renewals["due"] or renewals["last"]):
        _renewals(work, readings, renewals)
    if deliveries and (deliveries["due"] or deliveries["last"]):
        _deliveries(work, readings, deliveries)
    findings = sorted(work.findings, key=_rank)
    coverage = _coverage(readings, not_supported or [])
    whole = bool(readings) and all(r.rows is not None and r.whole for r in readings) and not not_supported
    return {
        "version": 1, "generated_at": now.isoformat(), "window_days": WINDOW_DAYS,
        "complete": whole, "summary": _summary(findings, coverage), "coverage": coverage,
        "metrics": work.metrics, "findings": findings, "recommendations": _recommend(findings),
        "no_action": "You can leave all of this as it is. Nothing is changed unless you start it.",
        "limits": ["Figures come from your apps' own records. Gravitre hasn't corrected them.",
                   "Things that happen together are shown together. That doesn't mean one caused the other.",
                   *((compared["notes"] if compared["state"] == "compared" else compared["text"][:1]) if compared else []),
                   *(line for part in (renewals, deliveries) if part and (part["due"] or part["last"] or part["state"] == "couldnt_check") for line in part["text"])],
        **({"marketing_to_sales": {**compared, "apps": sorted({r.app for r in readings if r.kind in ("ads", "deals")})}} if compared else {}),
        **({"renewals": {**renewals, "apps": sorted({r.app for r in readings if r.kind in ("subscriptions", "invoices", "tickets") and r.area in ("finance", "customers") and r.rows is not None}),
                          "figures": ["renewals_due", "renewed"], "figures_from": sorted({r.app for r in readings if r.kind == "subscriptions"})}} if renewals else {}),
        **({"deliveries": {**deliveries, "apps": sorted({r.app for r in readings if r.kind == "orders"}),
                            "figures": ["orders_due", "sent_in_time"], "figures_from": sorted({r.app for r in readings if r.kind == "orders"})}} if deliveries else {}),
    }


def without_removed_apps(briefing: dict[str, Any], connected: set[str]) -> dict[str, Any]:
    """An earlier briefing as it may be shown now. An app removed since takes its records, figures and findings with it."""
    if any((d.get("company") or {}).get("connector", "") not in {"", *connected} for d in (briefing.get("renewals") or {}).get("due") or []):  # And the customer's company in it.
        briefing = {**briefing, "renewals": {**briefing["renewals"], "due": [d if (d.get("company") or {}).get("connector") in connected else {k: v for k, v in d.items() if k != "company"} for d in briefing["renewals"]["due"]]}}
    rows = [x for a in briefing["coverage"]["areas"] for x in a["apps"] if x.get("connector")]
    gone: dict[str, str] = {}
    for x in rows:  # An app read for two things has a name for each. Its first is the app's own.
        if isinstance(x["connector"], str) and x["connector"] not in connected:
            gone.setdefault(x["app"], x["label"])
    removed = sorted(gone.values())
    # Messages are kept together, so one app's removal takes them all. With only the app known, losing any account of it counts.
    lost = {f"app:{app.split('-')[0]}" for app in gone}
    mixed = {x["app"]: x["label"] for x in rows if isinstance(x["connector"], list) and any(c not in connected or c in lost for c in x["connector"])}
    gone |= mixed
    labels = {x["label"] for x in rows if x["app"] in gone}
    if not gone:
        return briefing
    # A figure over two accounts of one app carries the first one's name, and goes when either does.
    shared = {key for part in ("renewals", "deliveries") if set((briefing.get(part) or {}).get("figures_from", [])) & set(gone) for key in briefing[part]["figures"]}
    metrics = [m for m in briefing["metrics"] if m["app"] not in gone and m["key"] not in shared]
    kept = {m["id"] for m in metrics}
    findings = [f for f in briefing["findings"] if set(f["metrics"]) <= kept and not set(f["sources"]) & labels and f["id"].split(":")[0] not in gone]
    shown = {f["id"] for f in findings}
    areas = []
    for a in briefing["coverage"]["areas"]:
        apps = [x for x in a["apps"] if x["app"] not in gone]
        states = {x["state"] for x in apps}
        areas.append({**a, "apps": apps, "state": "not_connected" if not apps else next(iter(states)) if len(states) == 1 else "partly"})
    coverage = {**briefing["coverage"], "areas": areas}
    notices = [*([f"{_listed(removed)} {'has' if len(removed) == 1 else 'have'} been removed since, so {'its' if len(removed) == 1 else 'their'} records aren't shown."] if removed else []),
               *(["Customer messages aren't shown, because an app they may have come from has been removed."] if mixed else [])]
    for part in ("marketing_to_sales", "renewals", "deliveries"):
        block = briefing.get(part)
        if block and set(block["apps"]) & set(gone):
            briefing = {k: v for k, v in briefing.items() if k != part} | {"limits": [x for x in briefing["limits"] if x not in block["text"]]}
    return {**briefing, "metrics": metrics, "findings": findings, "coverage": coverage, "recommendations": [x for x in briefing["recommendations"] if x["finding_id"] in shown],
            "summary": [*_summary(findings, coverage), *notices], "removed": notices}
