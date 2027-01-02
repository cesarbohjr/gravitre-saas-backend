"""Which promised orders are late or may be, what could be done, and how an earlier list turned out.

Part of Analyze my business. The order system says what was promised and when an order left; it doesn't say when it arrived. So an order can be
shown to be late, and one that left in time is called just that. The promised dates are kept with the briefing: one moved later doesn't count.
Everything here is advice. No app connected here can move stock between orders or change a date with an approval.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from app.services.business_assessment import Reading, count, moment

DUE_DAYS = 30
SHORT_DAYS = 7  # Waiting for stock this close to its date is a sign. Further off it's usual.
GRACE = timedelta(days=1)  # Dates are kept in UTC, so a day here may end in the next one there.
DEFINITION = {
    "version": 1, "unit": "orders", "due_within_days": DUE_DAYS,
    "due": "Confirmed orders with a promised date in this window and goods that haven't all left.",
    "in_time": "All that was ordered left no more than a day after the date first listed. Whether it arrived isn't known.",
    "late": "Something in it left more than a day after that date, or still hasn't left. An order sent in parts counts by its last part.",
    "part": "What left was in time, but less than was ordered, and nothing more is planned.",
    "cancelled": "The order, or every delivery in it, was cancelled. Not counted in the share.",
    "unknown": "The order system doesn't show it any more, shows no goods or no date for them, or goods came back or in, so it can't be told.",
}
RANKER = "recommendation_ranker"
NO_CHANGE, SEND_FIRST, MOVE_STOCK, NEW_DATE, EARLIER_STEP = "no_change", "send_first", "move_stock", "new_date", "earlier_step"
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


def _how_it_went(order: dict[str, Any] | None, promised: datetime, *, was_late: bool = False) -> str:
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
    return "in_time" if order["left"] == "all" else "part"


def _tally(some: list[str]) -> dict[str, int]:
    return {k: some.count(k) for k in ("in_time", "late", "part", "cancelled", "unknown")} | {"total": len(some), "counted": len(some) - some.count("cancelled")}


def _short(order: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """What an order still waits for, each with the delivery it belongs to."""
    return [(d, i) for d in _open(order) for i in d["items"] if i["state"] in {"confirmed", "partially_available"}]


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


def investigate_deliveries(readings: list[Reading], *, now: datetime, earlier: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """``earlier`` is the list an older briefing kept, whose dates have passed. None when no order system is connected."""
    books = [r for r in readings if r.kind == "orders"]
    if not books:
        return None
    if missing := [f"{r.label} couldn't be read{': ' + r.reason if r.reason else '.'}" for r in books if r.rows is None]:
        return stopped(missing)
    partly = [r.label for r in books if not r.complete]
    text = [f"Only part of {name} was read, so more orders may be due or late." for name in partly]
    until, due, swaps = now + timedelta(days=DUE_DAYS), [], []
    for r in books:
        waiting = [o for o in r.rows or [] if o["state"] == "confirmed" and _still_to_go(o) and o["promised"] <= until]
        told = []
        for o in waiting:
            open_ones = _open(o)
            short = bool(_short(o))
            reasons = [name for name, yes in (
                ("past", now > o["promised"] + GRACE), ("planned_late", any(d["way"] in _TO_CUSTOMER and d["planned"] and d["planned"] > o["promised"] + GRACE for d in open_ones)),
                ("stock", short and now <= o["promised"] + GRACE and o["promised"] <= now + timedelta(days=SHORT_DAYS))) if yes]
            told.append((o, {"id": o["id"], "connector": str(r.connector), "name": o["name"], "customer": o["customer"], "due": o["promised"].isoformat(), "amount": o["amount"], "currency": o["currency"],
                             "reasons": reasons, "ready": not short and any(d["state"] == "assigned" for d in open_ones), "short": short,
                             "part_ready": short and any(d["state"] == "assigned" for d in open_ones)}))
        # Two accounts stay apart: stock is never offered from one to the other.
        swaps += _swaps([o for o, t in told if t["reasons"] and t["short"]], [o for o in r.rows or [] if o["state"] == "confirmed" and not any(t["id"] == o["id"] and t["reasons"] for _, t in told)], str(r.connector))
        due += [t for _, t in told]
    due.sort(key=lambda d: (d["due"], d["id"]))
    risky = [d for d in due if d["reasons"]]

    last = None
    if not partly:  # Counted in part, orders that were sent would look gone.
        if listed := [d for d in (earlier or {}).get("due") or [] if d["connector"] in {str(r.connector) for r in books}]:  # Not of an account removed since.
            have = {(str(r.connector), o["id"]): o for r in books for o in r.rows or []}
            went = [_how_it_went(have.get((d["connector"], d["id"])), moment(d["due"]), was_late="past" in d.get("reasons", [])) for d in listed if moment(d["due"])]  # type: ignore[arg-type]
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
                    else "The same orders were counted, by the dates first listed. A promise moved since doesn't make one in time.")

    movable = {(m["connector"], m["order"]) for m in swaps}
    groups: dict[str, list[dict[str, Any]]] = {SEND_FIRST: [], MOVE_STOCK: [], EARLIER_STEP: [], NEW_DATE: []}
    for d in risky:
        groups[SEND_FIRST if d["ready"] else EARLIER_STEP if not d["short"] else MOVE_STOCK if (d["connector"], d["id"]) in movable else NEW_DATE].append(d)
    options = [{"kind": NO_CHANGE, "advice_only": False, "orders": []},
               *({"kind": k, "advice_only": True, "orders": [{"id": d["id"], "connector": d["connector"]} for d in some], "part_ready": sum(d["part_ready"] for d in some)} for k, some in groups.items() if some)]
    # What can go out as it is comes first, then what takes from another order, then finding out, then asking the customer to wait.
    first = next((o["kind"] for o in options if o["kind"] != NO_CHANGE), NO_CHANGE) if due else None
    past = [d for d in due if "past" in d["reasons"]]
    ahead = [d for d in due if d not in past]
    goal = {"metric": "Orders sent in time", "baseline": 0, "target": len(ahead), "unit": "orders", "days": (moment(ahead[-1]["due"]) - now).days + 2} if risky and ahead else None  # type: ignore[operator]
    return {"state": "compared" if due else "none_due", "definition": DEFINITION, "from": now.isoformat(), "to": until.isoformat(), "due": due, "at_risk": len(risky), "last": last,
            "options": options, "moves": swaps, "first": first, "goal": goal, "text": text,
            "models": [{"name": RANKER, "state": "skipped", "changed": False, "why": "Nothing here can carry these out yet, so there are no checked results for it to learn from."}]}


def reasons_told(risky: list[dict[str, Any]]) -> str:
    return ", ".join(f"{n} {words}" for key, words in _REASONS.items() if (n := sum(key in d["reasons"] for d in risky)))


def next_step(found: dict[str, Any]) -> str:
    """What could be done, for how many, each as advice."""
    size = {o["kind"]: len(o["orders"]) for o in found["options"]}
    told = []
    if n := size.get(SEND_FIRST, 0):
        told.append(f"{count(n, 'order')} {'is' if n == 1 else 'are'} ready for the next step and could go first.")
    if n := size.get(MOVE_STOCK, 0):
        one = found["moves"][0]["moves"][0]
        told.append(f"{count(n, 'order')} could use stock set aside for a later one, such as {'up to ' if one['at_most'] else ''}{one['quantity']:g} of {one['product']} from {one['from_name']} "
                    f"for {found['moves'][0]['name']}. That may make the later one late.")
    if n := size.get(EARLIER_STEP, 0):
        told.append(f"{count(n, 'order')} {'waits' if n == 1 else 'wait'} for an earlier step, such as picking, or {'has' if n == 1 else 'have'} no delivery planned. Look there first.")
    if n := size.get(NEW_DATE, 0):
        told.append(f"For {count(n, 'order')} no later order has stock set aside that would cover {'it' if n == 1 else 'them'}, so you could agree a new date with the customer.")
    if n := sum(o.get("part_ready", 0) for o in found["options"]):
        told.append(f"{count(n, 'order')} {'has' if n == 1 else 'have'} a part that could go now.")
    return " ".join([*told, "Stock that isn't set aside, and what each choice costs, aren't read here. This is advice: Gravitre can't carry it out in this app."])
