"""Which customers are due to renew, what stands in the way of it, and how the last ones turned out.

Part of Analyze my business. Billing alone says who is due and who renewed. The list of who was due is kept with the briefing, with its dates,
so a later one counts the same customers: a date moved since, a finished task or a sent message never counts as a renewal. Nothing is carried out.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from app.services.business_assessment import MAX_RECORDS_SHOWN, Reading, _past, count, moment
from app.services.business_assessment_reads import _stripe, _subscription

DUE_DAYS = 30
OLD_TICKET_DAYS = 7
SETTLED_DAYS = 7  # After a renewal date, for the payment to be taken or to fail. Until then only a paid invoice shows it came.
DEFINITION = {
    "version": 1, "unit": "customers", "due_within_days": DUE_DAYS,
    "share": "Customers who renewed, of all that were due. Those pending and those that couldn't be told stay in the count.",
    "source": "Billing alone: each plan's state and period, and its invoices. Support tickets only say who needs a look. As of when it was read for the briefing.",
    "due": "Customers in billing with a paid plan whose current period ends in this window. A customer with several plans counts once. A free trial isn't a renewal.",
    "renewed": "Every plan that was due is active, or ended at least a week into a new period that was paid for. Its new period began on or after the date it was due, and no invoice since for it, or that names no plan, is open or written off. One paid by invoice needs a paid invoice of its own, and so does any other in the first week.",
    "ended": "A plan that was due has been cancelled or stopped since, without a paid new period of at least a week, and no other plan of the customer began within a week of it.",
    "pending": "Its date, and the week a payment may take, haven't passed, or its payment hasn't come or is paused.",
    "unknown": "Billing doesn't have it any more, its date was moved, another plan took its place, or no invoice shows, so it can't be told.",
}
RANKER, CHURN = "recommendation_ranker", "churn_risk_scorer"
NO_CHANGE, FOLLOW_UP, OUTREACH, ESCALATE = "no_change", "follow_up", "outreach", "escalate"
FOLLOW_UP_PLAY = "renewals_follow_up"
PLAYS = {NO_CHANGE: "renewals_no_change", FOLLOW_UP: FOLLOW_UP_PLAY, OUTREACH: "churn-risk-intervention", ESCALATE: "renewals_escalate"}  # Nothing here escalates for anyone: that one is always advice.
MAX_LOOKED_UP = 10
# Mail anyone can have, whatever follows the name: yahoo.com and yahoo.co.uk. Leaving out a company that has such a name costs a match, not a mistake.
_ANYONES = set("""gmail googlemail outlook hotmail live msn yahoo ymail rocketmail icloud me mac aol aim proton protonmail pm gmx web mail email fastmail hey duck tuta tutanota zoho yandex inbox
    qq 163 126 yeah sina foxmail naver daum hanmail nate rediffmail comcast verizon att sbcglobal bellsouth cox charter spectrum earthlink juno btinternet btopenworld sky virginmedia talktalk ntlworld blueyonder
    orange wanadoo free laposte sfr neuf libero virgilio tiscali alice t-online freenet arcor bluewin telenet skynet ziggo kpnmail planet bigpond optusnet iinet shaw rogers sympatico telus videotron
    uol bol terra ig seznam centrum wp o2 onet interia abv ukr rambler bk list""".split())
_REASONS = {"leaving": "already set to end", "unpaid": "with an overdue invoice or a failed payment", "waiting": f"with a ticket open for over {OLD_TICKET_DAYS} days"}


def _domain(email: str) -> str:
    return email.rpartition("@")[2]


def _anyones(email: str) -> bool:
    return _domain(email).split(".")[0] in _ANYONES


def _accounts(plans: list[Reading]) -> dict[tuple[str, str], list[dict[str, Any]]]:
    """Each customer's plans, once each. Two billing accounts stay apart: the same id in both is two customers."""
    found: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in plans:
        for s in r.rows or []:
            found.setdefault((str(r.connector), s["customer_id"]), []).append(s)
    return found


def _replaced(plan: dict[str, Any], mine: list[dict[str, Any]]) -> bool:
    """Another plan of the same customer began about when this one ended, as when someone is moved to a new one."""
    ended = plan["ended"]
    return bool(ended) and any(s["id"] != plan["id"] and s["state"] in {"active", "late"} and s["created"] and abs(s["created"] - ended) <= timedelta(days=7) for s in mine)


def _paid(plan: dict[str, Any], since: datetime, bills: list[dict[str, Any]], now: datetime) -> str:
    """Whether a new period was paid for. An active plan alone doesn't say: an invoice may be open, or taking payment paused.
    An invoice for another plan says nothing here. One that names no plan can only raise a doubt, never prove the payment."""
    new = [b for b in bills if b["created"] and b["created"] >= since - timedelta(days=1) and b["plan"] in (None, plan["id"])]
    if plan["paused"] or any(b["state"] == "open" for b in new):
        return "pending"
    if any(not b["paid"] for b in new):
        return "unknown"  # Written off isn't paid, though the plan runs on.
    if any(b["plan"] and b["renews"] for b in new):
        return "renewed"
    if now < since + timedelta(days=SETTLED_DAYS):
        return "pending"  # Its invoice may still be a draft, which isn't read.
    return "unknown" if plan["invoiced"] else "renewed"


def _left_later(plan: dict[str, Any], since: datetime, bills: list[dict[str, Any]], now: datetime) -> bool:
    """It ended, at least a week into a new period that was paid for. So it did renew, whenever this is asked."""
    long = plan["began"] and plan["began"] >= since - timedelta(days=1) and plan["ended"] and plan["ended"] >= since + timedelta(days=SETTLED_DAYS)
    return bool(long) and any(b["plan"] == plan["id"] and b["renews"] and b["created"] and b["created"] >= since - timedelta(days=1) for b in bills) and _paid(plan, since, bills, now) == "renewed"


def _how_it_went(due: dict[str, Any], plans: dict[tuple[str, str], dict[str, Any]], mine: list[dict[str, Any]], bills: list[dict[str, Any]], now: datetime) -> str:
    """One customer from an earlier list, by what billing says now about the same plans."""
    said = []
    for p in due["plans"]:
        plan, was = plans.get((due["connector"], p["id"])), moment(p["due"])
        if plan is None or was is None:
            said.append("unknown")
        elif plan["state"] == "ended":
            said.append("renewed" if _left_later(plan, was, bills, now) else "unknown" if _replaced(plan, mine) else "ended")
        elif plan["state"] == "active" and plan["began"] and plan["began"] >= was - timedelta(days=1):
            said.append(_paid(plan, was, bills, now))
        elif plan["state"] == "late" or now < was + timedelta(days=SETTLED_DAYS):
            said.append("pending")
        else:
            said.append("unknown")  # Still active, without a new period on its date: the date was moved.
    return next((x for x in ("ended", "unknown", "pending") if x in said), "renewed")


def one_renewal(raw: dict[str, Any], others: list[dict[str, Any]], invoices: list[dict[str, Any]], *, due: datetime, now: datetime, followed_up: datetime | None = None) -> dict[str, Any]:
    """One plan's renewal by what billing says now, told as the lists above tell it. ``due`` is the date it was first due, whatever it was moved to.
    ``open``: it can still be followed up, so its date hasn't passed or been moved."""
    plan = _subscription(raw)
    if not plan:
        return {"state": "unknown", "open": False}
    mine = [s for s in map(_subscription, others) if s]
    bills = [b for b in map(_stripe, invoices) if b]
    state = _how_it_went({"connector": "", "plans": [{"id": plan["id"], "due": due.isoformat()}]}, {("", plan["id"]): plan}, mine, bills, now)
    still = state == "pending" and plan["state"] in {"active", "late"} and now < due and plan["until"] is not None and abs(plan["until"] - due) <= timedelta(days=1)
    # Followed up once its date had passed, whatever billing says isn't this follow-up's result.
    return {"state": "after_due" if followed_up and followed_up >= due else state, "open": still}


def how_listed(readings: list[Reading], listed: list[dict[str, Any]], now: datetime) -> list[str]:
    """How each customer of an older list went. All of billing has to have been read."""
    plans, bills = [r for r in readings if r.kind == "subscriptions"], {}
    for r in readings:
        for i in (r.rows or []) if r.kind == "invoices" else []:
            if i.get("customer_id"):
                bills.setdefault((str(r.connector), i["customer_id"]), []).append(i)
    accounts, now_plans = _accounts(plans), {(str(r.connector), s["id"]): s for r in plans for s in r.rows or []}
    return [_how_it_went(d, now_plans, accounts.get((d["connector"], d["id"]), []), bills.get((d["connector"], d["id"]), []), now) for d in listed]


def _tally(some: list[str]) -> dict[str, int]:
    return {k: some.count(k) for k in ("renewed", "ended", "pending", "unknown")} | {"total": len(some)}


def _last_days(accounts: dict[tuple[str, str], list[dict[str, Any]]], bills: dict[tuple[str, str], list[dict[str, Any]]], now: datetime) -> dict[str, Any]:
    """Without an earlier list: the plans whose period turned in the last days. A date moved meanwhile can't be seen this way."""
    since, went = now - timedelta(days=DUE_DAYS), []
    for who, plans in accounts.items():
        said = []
        for s in plans:
            began, until, older = s["began"], s["until"], s["created"]
            turned = bool(began and older and since < began <= now and older < began - timedelta(days=1)) and not s["trial"]
            if s["state"] == "ended" and s["ended"] and s["ended"] > since:
                # It was due if its time ran out, or had just started again. One stopped long before its date wasn't.
                if turned or (until and since < until <= now and not s["trial"]):
                    said.append("renewed" if turned and _left_later(s, began, bills.get(who, []), now) else "unknown" if _replaced(s, plans) else "ended")
            elif s["state"] in {"active", "late"} and turned:
                said.append(_paid(s, began, bills.get(who, []), now) if s["state"] == "active" else "pending")
        if said:
            went.append(next((x for x in ("ended", "unknown", "pending") if x in said), "renewed"))
    return {**_tally(went), "from": since.isoformat(), "to": now.isoformat(), "how": "billing"}


def stopped(why: list[str]) -> dict[str, Any]:
    return {"state": "couldnt_check", "definition": DEFINITION, "due": [], "at_risk": 0, "last": None, "options": [], "first": None, "goal": None, "text": why,
            "models": [{"name": n, "state": "skipped", "why": "There was nothing to compare, so it wasn't asked.", "changed": False} for n in (CHURN, RANKER)]}


def results_told(ranked: list[dict[str, Any]], words: dict[str, str]) -> str:
    """The numbers behind it: 1 of 5 renewed after a follow-up."""
    return "".join(f" {done['worked']} of {done['checked']} {words[o['kind']]}." for o in ranked if (done := o.get("past_results")) and o["kind"] in words)


def pressing(listed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Customers with an old open problem who are also leaving or haven't paid. One reason alone is for whoever looks after them."""
    return [d for d in listed if "waiting" in d["reasons"] and len(d["reasons"]) > 1]


def _maybe_one(due: list[dict[str, Any]], accounts: dict[tuple[str, str], list[dict[str, Any]]]) -> list[list[str]]:
    """Customers due who share a billing email, or a company's own domain. They may be one company, or one bookkeeper's, so they are told apart and not merged."""
    groups: list[tuple[set[str], list[str]]] = []
    for d in due:
        mail = {s["email"] for s in accounts[(d["connector"], d["id"])] if s.get("email")}
        keys, names = mail | {"@" + _domain(m) for m in mail if not _anyones(m)}, [d["name"]]
        for g in [g for g in groups if g[0] & keys]:
            groups.remove(g)
            keys, names = keys | g[0], g[1] + names
        groups.append((keys, names))
    return [names for _, names in groups if len(names) > 1]


def _options(risky: list[dict[str, Any]], connected: set[str]) -> list[dict[str, Any]]:
    """What could be done, each with the Play that does it. One whose apps aren't connected is advice only."""
    needs = {NO_CHANGE: [], FOLLOW_UP: [{"stripe"}, {"hubspot"}], OUTREACH: [{"stripe"}, {"intercom", "gmail", "zendesk", "freshdesk"}]}
    advice = {ESCALATE}
    only_money = sum(d["reasons"] == ["unpaid"] for d in risky)
    score = {NO_CHANGE: 0.5,
             FOLLOW_UP: 0.6 if len(risky) > only_money else 0.55 if risky else 0.4,  # Someone should look before a customer with an open problem is written to.
             OUTREACH: 0.6 if risky and only_money == len(risky) else 0.52 if risky else 0.35,
             ESCALATE: 0.65 if pressing(risky) else 0.3}
    return [{"id": PLAYS[k], "play_key": PLAYS[k], "kind": k, "confidence": score[k], "advice_only": k in advice or not all(some & connected for some in needs[k])} for k in (NO_CHANGE, FOLLOW_UP, OUTREACH, ESCALATE)]


async def investigate_renewals(readings: list[Reading], *, now: datetime, org_id: str, connected: set[str], ranker: Any, earlier: dict[str, Any] | None = None,
                               find_company: Callable[[str], dict[str, Any] | None] | None = None) -> dict[str, Any] | None:
    """``earlier`` is the list an older briefing kept, whose dates have passed. None when no billing app is connected.
    ``find_company`` says which one company in the CRM has a web address, and raises LookupError when it couldn't ask; that address isn't kept."""
    plans = [r for r in readings if r.kind == "subscriptions"]
    if not plans:
        return None
    if missing := [f"{r.label} couldn't be read{': ' + r.reason if r.reason else '.'}" for r in plans if r.rows is None]:
        return stopped(missing)
    until, accounts = now + timedelta(days=DUE_DAYS), _accounts(plans)
    partly = [r.label for r in plans if not r.complete]
    text = [f"Only part of {name} was read, so there may be more customers due." for name in partly]

    overdue: dict[tuple[str, str], list[dict[str, Any]]] = {}
    bills: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in readings:
        for i in (r.rows or []) if r.kind == "invoices" else []:
            if i.get("customer_id"):
                bills.setdefault((str(r.connector), i["customer_id"]), []).append(i)
                if i["state"] == "open" and _past(i.get("due"), now):
                    overdue.setdefault((str(r.connector), i["customer_id"]), []).append(i)
    people: dict[str, set[tuple[str, str]]] = {}
    for who, mine in accounts.items():
        for email in {s["email"] for s in mine if s.get("email")}:
            people.setdefault(email, set()).add(who)
            if not _anyones(email):
                people.setdefault("@" + _domain(email), set()).add(who)
    waiting: dict[tuple[str, str], list[dict[str, Any]]] = {}
    desks = [r for r in readings if r.kind == "tickets" and r.area == "customers"]
    nobodys = 0
    for r in desks:
        for t in r.rows or []:
            if t["state"] != "open" or t["created"] > now - timedelta(days=OLD_TICKET_DAYS):
                continue
            email = t.get("email") or ""
            # By the billing address, or its company's own domain when one customer alone has it.
            match = people.get(email) or (people.get("@" + _domain(email)) if email and not _anyones(email) else None) or set()
            if len(match) == 1:
                waiting.setdefault(next(iter(match)), []).append(t)
            else:
                nobodys += 1

    due = []
    for who, mine in accounts.items():
        ending = [s for s in mine if s["state"] in {"active", "late"} and not s["trial_now"] and s["until"] and now <= s["until"] <= until]
        if not ending:
            continue
        reasons = [name for name, yes in (("leaving", any(s["leaving"] for s in ending)), ("unpaid", who in overdue or any(s["state"] == "late" for s in ending)), ("waiting", who in waiting)) if yes]
        same = {s["currency"] for s in ending}
        first = min(s["until"] for s in ending)
        due.append({"id": who[1], "connector": who[0], "name": next((s["name"] for s in ending if s["name"]), None) or who[1], "due": first.isoformat(),
                    "amount": round(sum(s["amount"] for s in ending), 2) if len(same) == 1 and all(s["amount"] is not None for s in ending) else None,
                    "currency": next(iter(same)) if len(same) == 1 else None, "plans": [{"id": s["id"], "due": s["until"].isoformat()} for s in ending], "reasons": reasons,
                    "evidence": [x["id"] for x in [*overdue.get(who, []), *waiting.get(who, [])]][:2 * MAX_RECORDS_SHOWN]})
    due.sort(key=lambda d: (d["due"], d["id"]))
    risky = [d for d in due if d["reasons"]]
    for names in (same := _maybe_one(due, accounts))[:MAX_RECORDS_SHOWN]:
        text.append(f"{', '.join(names[:3])}{f' and {len(names) - 3} more' if len(names) > 3 else ''} share a billing email or its domain, so they may be one company. Each is counted here.")
    if len(same) > MAX_RECORDS_SHOWN:
        text.append(f"{len(same) - MAX_RECORDS_SHOWN} more groups of customers due share one too.")
    looked, unread = risky[:MAX_LOOKED_UP] if find_company else [], False
    for d in looked:
        own = {_domain(s["email"]) for s in accounts[(d["connector"], d["id"])] if s.get("email") and not _anyones(s["email"])}
        # One company address on all its plans and on no other customer's, or nobody can say which company it is.
        if len(own) == 1 and len(people["@" + next(iter(own))]) == 1:
            try:
                company = find_company(next(iter(own)))  # type: ignore[misc]
            except LookupError:
                unread = True
                break
            if company:
                d["company"] = company
    if unread:
        text.append("HubSpot couldn't be read, so a follow-up may not be offered for every customer who needs one. Refresh to try again.")
    elif nobody := sum(not d.get("company", {}).get("owner") for d in looked):
        text.append(f"{count(nobody, 'customer')} who {'needs' if nobody == 1 else 'need'} a look couldn't be tied to one company with an owner in HubSpot, so a follow-up can't be asked for here.")

    if find_company and len(risky) > MAX_LOOKED_UP:
        text.append(f"Only the first {MAX_LOOKED_UP} of the {len(risky)} customers who need a look were looked up in HubSpot.")

    last = None
    if not partly:  # Counted in part, customers who renewed would look gone.
        # An account removed or connected again since can't say how its customers went.
        if listed := [d for d in (earlier or {}).get("due") or [] if d["connector"] in {str(r.connector) for r in plans}]:
            last = {**_tally(how_listed(readings, listed, now)), "from": earlier["from"], "to": earlier["to"], "how": "same_customers"}  # type: ignore[index]
        else:
            last = _last_days(accounts, bills, now)
        if last["unknown"] == last["total"]:  # None at all, or nobody could be told: a share would be made up.
            text += [f"How {count(last['total'], 'customer')} due before went couldn't be told."] if last["total"] else []
            last = None

    if not desks:
        text.append("No support app for customers was read, so open problems aren't taken into account.")
    elif nobodys:
        text.append(f"{count(nobodys, 'older open ticket')} couldn't be tied to one customer by email, so {'it isn' if nobodys == 1 else 'they aren'}'t counted here.")
    text.append("No app connected here says how much your customers use your product, so that isn't taken into account.")
    if last and any(r.kind == "invoices" and r.app in {p.app for p in plans} and (r.rows is None or not r.complete) for r in readings):
        text.append("Not every invoice was read, so an unpaid one may be missing from how the last ones went.")
    if last:
        text.append("How the last ones went was worked out from billing dates. A renewal date moved in between can't be seen." if last["how"] == "billing" else "The same customers were counted as when they were listed.")

    options = _options(risky, connected)
    ranked = await ranker.rank_recommendations([{k: o[k] for k in ("play_key", "kind", "confidence")} for o in options], org_id=org_id, proven_only=True) if due else []
    past = any(o["past_results_used"] for o in ranked)
    usual = max(options, key=lambda o: (o["confidence"], o["kind"] == NO_CHANGE))["kind"]
    first = ranked[0]["kind"] if past else usual
    if past:
        text.append("Earlier results here, checked in billing, had a say in what is put first." + results_told(ranked, {FOLLOW_UP: "renewed after a follow-up", OUTREACH: "renewed after being written to"}))
    models = [{"name": CHURN, "state": "skipped", "changed": False, "why": "It needs how active each customer is and how they answer email, and no app read here says that."},
              {"name": RANKER, "state": "used" if past else "skipped", "changed": past and first != usual,
               "why": "Results of earlier choices here, checked at their source, had a say." if past else "There are too few checked results of earlier choices here, or their use isn't switched on."}]
    staying = [d for d in due if "leaving" not in d["reasons"]]
    goal = {"metric": "Customers renewed", "baseline": 0, "target": len(staying), "of": len(due), "unit": "customers", "days": (moment(due[-1]["due"]) - now).days + 1 + SETTLED_DAYS,  # type: ignore[operator]
            } if risky and staying and first != NO_CHANGE else None
    return {"state": "compared" if due else "none_due", "definition": DEFINITION, "from": now.isoformat(), "to": until.isoformat(), "due": due, "at_risk": len(risky), "last": last,
            "options": options, "first": first if due else None, "goal": goal, "models": models, "text": text}


def reasons_told(risky: list[dict[str, Any]]) -> str:
    """2 already set to end, 1 with an overdue invoice. A customer with two reasons is in both."""
    return ", ".join(f"{n} {words}" for key, words in _REASONS.items() if (n := sum(key in d["reasons"] for d in risky)))


def last_list(rows: list[dict[str, Any]], now: datetime, *, part: str = "renewals", version: Any = DEFINITION["version"], settled: int = SETTLED_DAYS) -> dict[str, Any] | None:
    """The newest kept list whose every date, and the days it takes to know, have passed."""
    for row in rows:
        kept = row.get(part) or {}
        ended = moment(kept.get("to"))
        if kept.get("due") and ended and (kept.get("definition") or {}).get("version") == version and ended + timedelta(days=settled) <= now:
            return kept
    return None
