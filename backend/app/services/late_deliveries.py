"""Which promised orders are late or may be, what could be done, and how an earlier list turned out.

Part of Analyze my business. The order system says what was promised and when an order left; it doesn't say when it arrived. So an order can be
shown to be late, and one that left in time is called just that. The promised dates are kept with the briefing: one moved later doesn't count.
One thing can be done from here, with an approval: a delivery that has all its goods and is only planned too late can be planned for the promised date.
The rest is advice. No app connected here can set stock aside, move it between orders or agree a new date.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Callable

from app.services.business_assessment import Reading, count, moment
from app.services.renewals import last_list, results_told

DUE_DAYS = 30
SHORT_DAYS = 7  # Waiting for stock this close to its date is a sign. Further off it's usual.
COUNTED_DAYS, KNOWN_DAYS = 45, 120  # How old a list may be to be counted again, and to say what an order was first promised for.
GRACE = timedelta(days=1)  # Dates are kept in UTC, so a day here may end in the next one there.
DEFINITION = {
    "version": 2, "unit": "orders", "due_within_days": DUE_DAYS,
    "share": "Those in time, of all that were due and not cancelled. What couldn't be told stays in the count.",
    "source": "The order system alone: the order's promised date, what is ordered and has left on its lines, and its deliveries. As of when it was read for the briefing.",
    "due": "Confirmed orders with a promised date in this window and goods that haven't all left.",
    "in_time": "All that was ordered left no more than a day after the date in the first briefing that listed it. Whether it arrived isn't known.",
    "late": "Something in it left more than a day after that date, or still hasn't left. An order sent in parts counts by its last part.",
    "part": "What left was in time, but less than was ordered, and nothing more is planned.",
    "cancelled": "The order, or every delivery in it, was cancelled. Not counted in the share.",
    "unknown": "The order system doesn't show it any more, shows no goods or no date for them, goods came back or in, or less is ordered than when it was listed, so it can't be told.",
}
RANKER = "recommendation_ranker"
NO_CHANGE, PLAN_EARLIER, SEND_FIRST, FREE_STOCK, MOVE_STOCK, LOOK_AT_STOCK, NEW_DATE, EARLIER_STEP = "no_change", "plan_earlier", "send_first", "free_stock", "move_stock", "look_at_stock", "new_date", "earlier_step"
PLAN_PLAY = "deliveries_plan_earlier"
# What can go out as it is comes first, then stock nobody has a claim on, then what takes from another order, then finding out, then asking the customer to wait.
_USUAL = {NO_CHANGE: 0.5, PLAN_EARLIER: 0.6, SEND_FIRST: 0.58, FREE_STOCK: 0.57, MOVE_STOCK: 0.56, LOOK_AT_STOCK: 0.55, EARLIER_STEP: 0.54, NEW_DATE: 0.52}
_REASONS = {"past": "past the promised date and not sent", "planned_late": "planned to leave after the promised date", "stock": "waiting for stock with the date close"}
_TO_CUSTOMER = {"outgoing", "dropship"}


def _kept(order: dict[str, Any]) -> list[dict[str, Any]]:
    return [d for d in order["deliveries"] if d["state"] != "cancel"]


def _open(order: dict[str, Any]) -> list[dict[str, Any]]:
    """What still has to happen before all of it has left: its deliveries, and steps before them such as picking."""
    return [d for d in _kept(order) if d["state"] != "done" and d["way"] != "incoming"]


def _gone(order: dict[str, Any]) -> list[dict[str, Any]]:
    return [d for d in _kept(order) if d["state"] == "done" and d["way"] in _TO_CUSTOMER]


def _still_to_go(order: dict[str, Any]) -> bool:
    """Whether goods still have to leave: something is open, or nothing was sent and it wasn't all cancelled."""
    return order["left"] in ("some", "none") and bool(_open(order) or not order["deliveries"] or (order["left"] == "none" and _kept(order) and not _gone(order)))


def _how_it_went(order: dict[str, Any] | None, promised: datetime, *, was_late: bool = False, ordered: float | None = None) -> str:
    if order is None:
        return "late" if was_late else "unknown"  # Already past its date when it was listed.
    if order["state"] == "cancelled" or (order["left"] == "none" and order["deliveries"] and not _kept(order)):
        return "cancelled"
    if was_late:
        return "late"
    gone = _gone(order)
    # Goods coming in on an order may be a return, or sent straight from a supplier: neither its amounts nor its dates can then be read simply.
    if order["left"] is None or any(d["sent"] is None for d in gone) or any(d["way"] == "incoming" for d in _kept(order)):
        return "unknown"
    if any(d["sent"] > promised + GRACE for d in gone) or _still_to_go(order):
        return "late"
    if not gone or order["left"] == "none":
        return "unknown"  # What the order says and what its deliveries say don't agree.
    if ordered is not None and order["ordered"] < ordered - 1e-6:  # Lines that are added up don't always give the same last digit.
        return "unknown"  # Sending less than was promised isn't sending it in time. Whether the customer asked for less can't be seen.
    return "in_time" if order["left"] == "all" else "part"


def first_listed(rows: list[dict[str, Any]], now: datetime) -> tuple[dict[str, Any] | None, dict[tuple[str, str], dict[str, Any]]]:
    """From what briefings kept, newest first: the last list whose dates have passed, each order with the date it was first listed with,
    and every order as it was first listed. A briefing made after a promise moved would otherwise hide the move. Each list also carries
    what was known then, so it stays known when the first list is too old to be read."""
    first: dict[tuple[str, str], dict[str, Any]] = {}
    for row in reversed(rows):
        kept = row.get("deliveries") or {}
        for d in (kept.get("due") or []) if (kept.get("definition") or {}).get("version") == DEFINITION["version"] else []:
            known = d.get("first") or {}
            was = first.setdefault((d["connector"], d["id"]), {**d, "due": known.get("due") or d["due"], "ordered": known.get("ordered", d.get("ordered")), "reasons": list(d.get("reasons") or [])})
            if ("past" in (d.get("reasons") or []) or known.get("past")) and "past" not in was["reasons"]:
                was["reasons"].append("past")
    # No older than the orders read: one promised before those would look gone.
    recent = [row for row in rows if (made := moment(row.get("created_at"))) and made >= now - timedelta(days=COUNTED_DAYS)]
    last = last_list(recent, now, part="deliveries", version=DEFINITION["version"], settled=1)
    if last is None:
        return None, first
    since, until = moment(last["from"]), moment(last["to"])
    listed = {(d["connector"], d["id"]) for d in last["due"]}
    return {**last, "due": [d for key, d in first.items() if key in listed or ((when := moment(d["due"])) and since and until and since <= when <= until)]}, first


def to_bring_forward(order: dict[str, Any], now: datetime) -> dict[str, str] | None:
    """The one delivery that would send all of an order in time if it were planned for the promised date: everything still to send is in it
    and there, and only its date is too late. None when its date has come, or when anything else has to happen first."""
    open_ones = _open(order)
    if order["state"] != "confirmed" or order["left"] not in ("none", "some") or now >= order["promised"] or len(open_ones) != 1:
        return None
    (one,) = open_ones
    if one["way"] != "outgoing" or one["state"] != "assigned" or not one["items"] or any(i["state"] != "assigned" for i in one["items"]) or not one["planned"] or one["planned"] <= order["promised"] + GRACE:
        return None
    inside: dict[str, float] = {}
    for i in one["items"]:
        inside[str(i["product"])] = inside.get(str(i["product"]), 0) + i["quantity"]
    # The order may have been changed without its delivery, or the rest may have no delivery yet.
    if "None" in inside or inside.keys() != order["to_send"].keys() or any(abs(inside[k] - order["to_send"][k]) > 1e-6 for k in inside):
        return None
    return {"delivery": one["id"], "planned": one["planned"].isoformat(), "ordered": amount(order["ordered"]),
            "goods": ", ".join(f"{amount(i['quantity'])} {i['unit_name']} of {i['product_name']}" for i in sorted(one["items"], key=lambda i: i["id"]))}


def amount(quantity: float) -> str:
    return f"{quantity:.12g}"


def sent_in_time(order: dict[str, Any] | None, due: datetime, now: datetime, changed: datetime | None = None, ordered: float | None = None) -> str:
    """How one order went by the date promised and the amount ordered when it was changed, told as the lists above tell it. ``after_due``: what was changed was changed too late to count."""
    if changed and changed >= due:
        return "after_due"
    went = _how_it_went(order, due, ordered=ordered)
    return "pending" if went == "late" and order and _still_to_go(order) and now <= due + GRACE else went


def already_late(listed: dict[str, Any], at: datetime) -> bool:
    """Whether the date an order was first listed with had passed at ``at``, so it could no longer leave in time."""
    known = listed.get("first") or {}
    due = moment(known.get("due") or listed["due"])
    return "past" in (listed.get("reasons") or []) or bool(known.get("past")) or bool(due and at > due + GRACE)


def how_listed(readings: list[Reading], listed: list[dict[str, Any]], now: datetime) -> list[str]:
    """How each order of an older list went, by the date and amount it was first listed with. ``pending``: it can still leave in time. All of the app has to have been read."""
    have = {(str(r.connector), o["id"]): o for r in readings if r.kind == "orders" for o in r.rows or []}
    out = []
    for d in listed:
        known, order = d.get("first") or {}, have.get((d["connector"], d["id"]))
        due, late = moment(known.get("due") or d["due"]), "past" in (d.get("reasons") or []) or bool(known.get("past"))
        went = _how_it_went(order, due, was_late=late, ordered=known.get("ordered", d.get("ordered"))) if due else "unknown"
        out.append("pending" if went == "late" and not late and order and due and _still_to_go(order) and now <= due + GRACE else went)
    return out


def _tally(some: list[str]) -> dict[str, int]:
    return {k: some.count(k) for k in ("in_time", "late", "part", "cancelled", "unknown")} | {"total": len(some), "counted": len(some) - some.count("cancelled")}


def _short(order: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """What an order still waits for, each with the delivery it belongs to."""
    return [(d, i) for d in _open(order) for i in d["items"] if i["state"] in {"confirmed", "partially_available"}]


def _from_free(risky: list[dict[str, Any]], connector: str) -> tuple[list[dict[str, Any]], set[str]]:
    """Stock that is set aside for no one and would cover all an order here waits for, each line from one place: the same product, unit and company.
    The order promised first is served first, and nothing is offered twice. Also names the orders it isn't offered to though some of all it waits for is free: it may be
    spread over places, counted in another unit, or enough for what is missing, which can't be told from here."""
    have: dict[tuple[Any, ...], dict[str, Any]] = {}
    seen: set[tuple[Any, ...]] = set()
    for o in risky:
        mine: dict[tuple[Any, ...], dict[str, Any]] = {}
        for q in o["free"] or []:
            key = (q["product"], q["unit"], q["company"], q["place"])
            mine.setdefault(key, {"at": q["place_name"], "quantity": 0.0})["quantity"] += q["quantity"]  # One product can be there in several lots.
        have |= {k: v for k, v in mine.items() if k not in seen}
        seen |= set(mine)
    found = []
    for o in sorted(risky, key=lambda o: (o["promised"], o["id"])):
        taken: dict[tuple[Any, ...], float] = {}
        plan = []
        for d, i in _short(o):
            fits = next((k for k, v in sorted(have.items(), key=lambda kv: (kv[0][3] != d["place"], -kv[1]["quantity"])) if None not in k and k[:3] == (i["product"], i["unit"], d["company"])
                         and v["quantity"] - taken.get(k, 0) >= i["quantity"] - 1e-6), None)
            if fits is None:
                plan = []
                break
            taken[fits] = taken.get(fits, 0) + i["quantity"]
            plan.append({"product": i["product_name"], "quantity": i["quantity"], "at": have[fits]["at"], "at_most": i["state"] == "partially_available"})
        if plan:
            for k, n in taken.items():
                have[k]["quantity"] -= n
            found.append({"order": o["id"], "connector": connector, "name": o["name"], "goods": plan})
    offered = {f["order"] for f in found}
    left = {k[0] for k, v in have.items() if v["quantity"] > 1e-6} - {None}
    return found, {o["id"] for o in risky if o["id"] not in offered and all(i["product"] in left for _, i in _short(o))}


def _swaps(risky: list[dict[str, Any]], others: list[dict[str, Any]], connector: str) -> list[dict[str, Any]]:
    """Stock set aside for an order promised later that would cover all an order here waits for: the same product, unit and place. Each is offered once."""
    spare = [(o, d, i) for o in sorted(others, key=lambda o: o["promised"], reverse=True) for d in _open(o) for i in d["items"] if i["state"] == "assigned"]
    used: set[str] = set()
    found = []
    for o in risky:
        plan: list[dict[str, Any]] = []
        for d, i in _short(o):
            fits = next(((a, x) for a, b, x in spare if x["id"] not in used and x["id"] not in {p["item"] for p in plan} and a["promised"] > o["promised"] + GRACE
                         and (x["product"], x["unit"], b["place"]) == (i["product"], i["unit"], d["place"]) and None not in (x["product"], x["unit"], b["place"]) and x["quantity"] >= i["quantity"]), None)
            if fits is None:
                plan = []
                break
            plan.append({"item": fits[1]["id"], "from": fits[0]["id"], "from_name": fits[0]["name"], "from_promised": fits[0]["promised"].isoformat(), "product": i["product_name"], "quantity": i["quantity"], "at_most": i["state"] == "partially_available"})
        if plan:
            used |= {p["item"] for p in plan}
            found.append({"order": o["id"], "connector": connector, "name": o["name"], "moves": plan})
    return found


def stopped(why: list[str]) -> dict[str, Any]:
    return {"state": "couldnt_check", "definition": DEFINITION, "due": [], "at_risk": 0, "last": None, "options": [], "first": None, "goal": None, "text": why,
            "models": [{"name": RANKER, "state": "skipped", "changed": False, "why": "There was nothing to compare, so it wasn't asked."}]}


def investigate_deliveries(readings: list[Reading], *, now: datetime, earlier: dict[str, Any] | None = None, first: dict[tuple[str, str], dict[str, Any]] | None = None,
                           rank: Callable[[list[dict[str, Any]]], list[dict[str, Any]]] | None = None) -> dict[str, Any] | None:
    """``earlier`` is the list an older briefing kept, whose dates have passed, and ``first`` each order as it was first listed: see ``first_listed``. None when no order system is connected.
    ``rank`` puts choices in order by how earlier ones turned out here, where that is known."""
    books = [r for r in readings if r.kind == "orders"]
    if not books:
        return None
    if missing := [f"{r.label} couldn't be read{': ' + r.reason if r.reason else '.'}" for r in books if r.rows is None]:
        return stopped(missing)
    partly = [r.label for r in books if not r.complete]
    text = [f"Only part of {name} was read, so more orders may be due or late." for name in partly]
    until, due, swaps, free, some, unread = now + timedelta(days=DUE_DAYS), [], [], [], set(), []
    for r in books:
        waiting = [o for o in r.rows or [] if o["state"] == "confirmed" and _still_to_go(o) and o["promised"] <= until]
        told = []
        for o in waiting:
            # Promised for a later date than it was first listed with: what it was first promised for can't be kept by planning it for the new one.
            was = (first or {}).get((str(r.connector), o["id"])) or {}
            before = moment(was.get("due"))
            moved = bool(before) and o["promised"] > before + GRACE  # type: ignore[operator]
            cut = was.get("ordered") is not None and o["ordered"] < was["ordered"] - 1e-6
            open_ones = _open(o)
            short = bool(_short(o))
            reasons = [name for name, yes in (
                ("past", now > o["promised"] + GRACE), ("planned_late", any(d["way"] in _TO_CUSTOMER and d["planned"] and d["planned"] > o["promised"] + GRACE for d in open_ones)),
                ("stock", short and now <= o["promised"] + GRACE and o["promised"] <= now + timedelta(days=SHORT_DAYS))) if yes]
            told.append((o, {"id": o["id"], "connector": str(r.connector), "name": o["name"], "customer": o["customer"], "due": o["promised"].isoformat(), "amount": o["amount"], "currency": o["currency"],
                             "ordered": o["ordered"], **({"first_due": before.isoformat()} if moved else {}),  # type: ignore[union-attr]
                             **({"first": {"due": was["due"], "ordered": was.get("ordered"), "past": "past" in was["reasons"]}} if before else {}),
                             "reasons": reasons, "ready": not short and any(d["state"] == "assigned" for d in open_ones), "short": short,
                             "part_ready": short and any(d["state"] == "assigned" for d in open_ones),
                             **({"bring": bring} if "planned_late" in reasons and not moved and not cut and (bring := to_bring_forward(o, now)) else {})}))
        # Two accounts stay apart: stock is never offered from one to the other.
        short_ones = [o for o, t in told if t["reasons"] and t["short"]]
        unread += [o["free"] is None for o in short_ones]
        covered, partly_free = _from_free(short_ones, str(r.connector))
        free += covered
        some |= {(str(r.connector), n) for n in partly_free}
        swaps += _swaps([o for o in short_ones if o["id"] not in {c["order"] for c in covered}], [o for o in r.rows or [] if o["state"] == "confirmed" and not any(t["id"] == o["id"] and t["reasons"] for _, t in told)], str(r.connector))
        due += [t for _, t in told]
    due.sort(key=lambda d: (d["due"], d["id"]))
    risky = [d for d in due if d["reasons"]]

    last = None
    if not partly:  # Counted in part, orders that were sent would look gone.
        if listed := [d for d in (earlier or {}).get("due") or [] if d["connector"] in {str(r.connector) for r in books}]:  # Not of an account removed since.
            went = how_listed(books, [{**d, "first": None} for d in listed], now)  # As they were first listed already.
            last = {**_tally(went), "from": earlier["from"], "to": earlier["to"], "how": "same_orders"}  # type: ignore[index]
        else:
            went = [_how_it_went(o, o["promised"]) for r in books for o in r.rows or [] if now - timedelta(days=DUE_DAYS) <= o["promised"] < now - GRACE and o["left"]]
            last = {**_tally(went), "from": (now - timedelta(days=DUE_DAYS)).isoformat(), "to": (now - GRACE).isoformat(), "how": "order_system"}
        if last["unknown"] == last["counted"]:
            text += [f"How {count(last['counted'], 'order')} due before went couldn't be told."] if last["counted"] else []
            last = None
    if due or last:
        text.append("These records say when an order left, not when it arrived. One that left in time may still have arrived late.")
    if last:
        text.append("How the last ones went was worked out from the promised dates as they are now. One moved in between can't be seen." if last["how"] == "order_system"
                    else "The same orders were counted, by the dates they were first listed with. A promise moved since doesn't make one in time; one moved before any briefing listed it can't be seen.")
    if changed := sum("first_due" in d for d in due):
        text.append(f"{count(changed, 'order')} {'was' if changed == 1 else 'were'} promised for an earlier date before. {'It counts' if changed == 1 else 'They count'} by that one later.")

    nobodys = {(f["connector"], f["order"]) for f in free}
    movable = {(m["connector"], m["order"]) for m in swaps}
    groups: dict[str, list[dict[str, Any]]] = {PLAN_EARLIER: [], SEND_FIRST: [], FREE_STOCK: [], MOVE_STOCK: [], LOOK_AT_STOCK: [], EARLIER_STEP: [], NEW_DATE: []}
    for d in risky:
        groups[PLAN_EARLIER if "bring" in d else SEND_FIRST if d["ready"] else EARLIER_STEP if not d["short"] else FREE_STOCK if (d["connector"], d["id"]) in nobodys else MOVE_STOCK if (d["connector"], d["id"]) in movable else LOOK_AT_STOCK if (d["connector"], d["id"]) in some else NEW_DATE].append(d)
    options = [{"kind": NO_CHANGE, "confidence": _USUAL[NO_CHANGE], "advice_only": False, "orders": []},
               *({"kind": k, "confidence": _USUAL[k], "advice_only": k != PLAN_EARLIER, **({"play_key": PLAN_PLAY} if k == PLAN_EARLIER else {}), "orders": [{"id": d["id"], "connector": d["connector"]} for d in some], "part_ready": sum(d["part_ready"] for d in some)} for k, some in groups.items() if some)]
    usual = max(options, key=lambda o: o["confidence"] if o["kind"] != NO_CHANGE or len(options) == 1 else 0)["kind"]
    ranked = rank([{k: o.get(k) for k in ("play_key", "kind", "confidence")} for o in options]) if rank and groups[PLAN_EARLIER] else []
    past_results = any(o.get("past_results_used") for o in ranked)
    first = (ranked[0]["kind"] if past_results else usual) if due else None
    if past_results:
        text.append("Earlier results here, checked in the order system, had a say in what is put first." + results_told(ranked, {PLAN_EARLIER: "left in time after being planned earlier"}))
    ahead = [d for d in due if not already_late(d, now)]  # One promised again after its date had passed is late already.
    goal = {"metric": "Orders sent in time", "baseline": 0, "target": len(ahead), "unit": "orders", "days": (moment(ahead[-1]["due"]) - now).days + 2} if risky and ahead else None  # type: ignore[operator]
    return {"state": "compared" if due else "none_due", "definition": DEFINITION, "from": now.isoformat(), "to": until.isoformat(), "due": due, "at_risk": len(risky), "last": last,
            "options": options, "moves": swaps, "free": free, "free_unread": "all" if unread and all(unread) else "some" if any(unread) else None, "first": first, "goal": goal, "text": text,
            "models": [{"name": RANKER, "state": "used" if past_results else "skipped", "changed": past_results and first != usual,
                        "why": "Results of earlier choices here, checked at their source, had a say." if past_results else
                        "There are too few checked results of earlier choices here, or their use isn't switched on." if groups[PLAN_EARLIER] else "Nothing here can carry these out, so there are no checked results for it to go by."}]}


def reasons_told(risky: list[dict[str, Any]]) -> str:
    return ", ".join(f"{n} {words}" for key, words in _REASONS.items() if (n := sum(key in d["reasons"] for d in risky)))


def next_step(found: dict[str, Any]) -> str:
    """What could be done, for how many, each as advice."""
    size = {o["kind"]: len(o["orders"]) for o in found["options"]}
    told, left, unread = [], found["first"] == NO_CHANGE, found.get("free_unread")
    if here := size.get(PLAN_EARLIER, 0):
        told.append(f"{count(here, 'order')} {'has' if here == 1 else 'have'} all {'its' if here == 1 else 'their'} goods and {'is' if here == 1 else 'are'} only planned too late. {'It' if here == 1 else 'They'} could be planned for the promised date.")
    if n := size.get(SEND_FIRST, 0):
        told.append(f"{count(n, 'order')} {'is' if n == 1 else 'are'} ready for the next step and could go first.")
    if n := size.get(FREE_STOCK, 0):
        one = found["free"][0]["goods"][0]
        told.append(f"{count(n, 'order')} could use stock that isn't set aside for anyone, such as {'up to ' if one['at_most'] else ''}{one['quantity']:g} of {one['product']} in {one['at']} for {found['free'][0]['name']}. "
                    "Someone would have to set it aside, and bring it over first if it's kept elsewhere.")
    if n := size.get(MOVE_STOCK, 0):
        one = found["moves"][0]["moves"][0]
        told.append(f"{count(n, 'order')} could use stock set aside for a later one, such as {'up to ' if one['at_most'] else ''}{one['quantity']:g} of {one['product']} from {one['from_name']} "
                    f"for {found['moves'][0]['name']}. That may make the later one late.")
    if n := size.get(LOOK_AT_STOCK, 0):
        told.append(f"For {count(n, 'order')} there is some free stock, but no one place shows enough of it in the same unit and company. It may be spread out, or enough for what is still missing. Look there before agreeing a new date.")
    if n := size.get(EARLIER_STEP, 0):
        told.append(f"{count(n, 'order')} {'waits' if n == 1 else 'wait'} for an earlier step, such as picking, or {'has' if n == 1 else 'have'} no delivery planned. Look there first.")
    if n := size.get(NEW_DATE, 0):
        none = "no later order has stock set aside that" if unread else "no free stock and no later order's stock"
        told.append(f"For {count(n, 'order')} {none} would cover {'it' if n == 1 else 'them'}, so you could agree a new date with the customer.")
    if n := sum(o.get("part_ready", 0) for o in found["options"]):
        told.append(f"{count(n, 'order')} {'has' if n == 1 else 'have'} a part that could go now.")
    return " ".join([*(["Earlier results here don't speak for stepping in, so leaving it comes first."] if left else []), *told, *([f"Stock that isn't set aside couldn't be read{' for some of them' if unread == 'some' else ''}."] if unread else []), "What each choice costs isn't known here.",
                     *(["Planning a delivery earlier can be asked for from here, and is approved first."] if here and not left else []),
                     *([f"{'The rest' if here else 'This'} is advice: Gravitre can't carry it out in this app."] if not here or any(k != PLAN_EARLIER and n for k, n in size.items()) else [])])
