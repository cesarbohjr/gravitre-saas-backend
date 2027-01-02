"""Promised orders in Analyze my business: labelled made-up orders, and what may and may not be said of each."""
from __future__ import annotations

import json
from datetime import timedelta
from types import SimpleNamespace

import httpx
import pytest

from app.connectors import odoo
from app.services import business_assessment_reads as reads
from app.services import intelligence_overview_sweep_worker as worker
from app.services.business_assessment import Reading, assess, without_removed_apps
from app.services.late_deliveries import DEFINITION, first_listed, investigate_deliveries, to_bring_forward
from tests.services.test_business_assessment import NOW, ORG, Db, company, figure, found


def at(days): return (NOW + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")  # As Odoo writes a date: in UTC, without saying so.


def item(n, state="assigned", *, product=1, quantity=2, unit=1):
    return {"id": n, "product_id": [product, f"Product {product}"], "product_uom_qty": quantity, "product_uom": [unit, "Units"], "state": state}


def parcel(n, state="assigned", *items, planned=None, sent=None, place=8, way="outgoing"):
    return {"picking_type_code": way, "id": n, "name": f"OUT/{n}", "state": state, "scheduled_date": at(planned) if planned is not None else False, "date_done": at(sent) if sent is not None else False,
            "location_id": [place, "Stock"], "company_id": [1, "Us"], "items": list(items) or [item(n * 10, "done" if state == "done" else "assigned")]}


def stock(quantity, *, aside=0, product=1, unit=1, place=9, company=1):
    return {"product_id": [product, f"Product {product}"], "product_uom_id": [unit, "Units"], "location_id": [place, f"Shelf {place}"], "company_id": [company, "Us"] if company else False, "quantity": quantity, "reserved_quantity": aside}


def order(n, promised, *parcels, state="sale", left=None):
    """``left`` is what was ordered and what left, line by line. As what is in its deliveries says, when it isn't given."""
    inside = [(i["product_id"][0], i["product_uom_qty"], p["state"] == "done") for p in parcels if p["picking_type_code"] in ("outgoing", "dropship") for i in p["items"]]
    lines = [(wanted, sent, 1) for wanted, sent in left or []] or [(many, many * done, product) for product, many, done in inside] or [(1, 0, 1)]
    return {"goods": [{"id": k, "order_id": [n, "S"], "product_id": [product, f"Product {product}"], "product_uom_qty": wanted, "qty_delivered": sent} for k, (wanted, sent, product) in enumerate(lines)], "id": n, "name": f"S{n:03}", "partner_id": [n, f"Company {n}"], "amount_total": 100 * n, "currency_id": [1, "USD"], "state": state, "date_order": at(-90),
            "commitment_date": at(promised), "deliveries": list(parcels)}


def book(*orders, connector="c-odoo", complete=True):
    rows = [reads._odoo(o) for o in orders]
    assert None not in rows
    return Reading("odoo", "Odoo", "operations", "orders", rows, complete=complete, connector=connector)


def look(*orders, earlier=None, **more):
    rows = [book(*orders, **more)]
    told = investigate_deliveries(rows, now=NOW, earlier=earlier)
    return told, assess(rows, now=NOW, deliveries=told)


def reasons(told): return {d["id"]: d["reasons"] for d in told["due"]}


def test_which_orders_are_late_or_may_be():
    told, brief = look(
        order(1, -3, parcel(1)), order(2, -0.5, parcel(2)), order(3, 20, parcel(3, "assigned", planned=22)), order(4, 5, parcel(4, "confirmed", item(40, "confirmed", product=9))),
        order(5, 20, parcel(5, "confirmed", item(50, "confirmed", product=9))), order(6, 31, parcel(6)), order(7, 5, parcel(7, "done", sent=-1)), order(8, 5, parcel(8, "cancel")),
        order(9, -9, parcel(9), state="cancel"), order(10, 5), order(11, -4, parcel(11, "done", sent=-5), parcel(12)))
    assert reasons(told) == {"1": ["past"], "11": ["past"], "2": [], "3": ["planned_late"], "4": ["stock"], "5": [], "10": []}  # 11's second part hasn't left, and 10 has none planned.
    f = found(brief)["odoo:orders_at_risk"]
    assert f["title"] == "4 of 7 orders to send are late or may be" and f["detail"] == "2 past the promised date and not sent, 1 planned to leave after the promised date, 1 waiting for stock with the date close."
    assert [r["name"] for r in f["records"]] == ["S011", "S001", "S004", "S003"] and f["goal"]["target"] == 5 and figure(brief, "odoo:orders_due")["value"] == 7
    assert "Planning a delivery earlier can be asked for from here, and is approved first. The rest is advice: Gravitre can't carry it out in this app." in f["why"]
    assert [(d["id"], d["bring"]) for d in told["due"] if "bring" in d] == [("3", {"delivery": "3", "planned": (NOW + timedelta(days=22)).isoformat(), "ordered": "2", "goods": "2 Units of Product 1"})]
    json.dumps(brief)


def test_stock_is_offered_only_where_it_covers_the_order_and_once():
    def offered(*orders): return [(s["name"], [(m["from_name"], m["quantity"]) for m in s["moves"]]) for s in look(*orders)[0]["moves"]]

    needs = order(1, 2, parcel(1, "confirmed", item(10, "confirmed", quantity=3)))
    later = lambda n=2, promised=20, **more: order(n, promised, parcel(n, "assigned", item(n * 10, quantity=more.pop("quantity", 3), **more)))  # noqa: E731
    assert offered(needs, later()) == [("S001", [("S002", 3.0)])]
    assert offered(needs, later(quantity=2)) == offered(needs, later(product=5)) == offered(needs, later(unit=2)) == offered(needs, later(promised=2.5)) == []
    assert offered(needs, order(2, 20, parcel(2, "assigned", item(20, quantity=3), place=9))) == []  # Kept somewhere else.
    assert offered(needs, order(2, 20, parcel(2, "done", item(20, "done", quantity=3), sent=-1))) == []  # Already gone.
    assert offered(needs, order(3, 3, parcel(3, "confirmed", item(30, "confirmed", quantity=3))), later()) == [("S001", [("S002", 3.0)])]  # One lot, one order.
    both = order(1, 2, parcel(1, "confirmed", item(10, "confirmed", quantity=3), item(11, "confirmed", product=7)))
    assert offered(both, later()) == []  # Half an order doesn't leave.
    assert offered(both, later(), later(3, 25, product=7, quantity=5)) == [("S001", [("S002", 3.0), ("S003", 2.0)])]
    apart = [book(needs), book(later(), connector="c-other")]
    assert investigate_deliveries(apart, now=NOW)["moves"] == []  # Another account's stock.


def test_free_stock_is_offered_only_where_it_is_really_free_and_once():
    short = lambda n=1, promised=2, quantity=3, **more: order(n, promised, parcel(n, "confirmed", item(n * 10, "confirmed", quantity=quantity, **more)))  # noqa: E731

    def offered(*orders, free):
        return [(f["name"], [(g["quantity"], g["product"], g["at"]) for g in f["goods"]]) for f in look(*({**o, "free": free} for o in orders))[0]["free"]] 

    assert offered(short(), free=[stock(5, aside=2)]) == [("S001", [(3.0, "Product 1", "Shelf 9")])]
    for free in ([stock(5, aside=3)], [stock(5, product=2)], [stock(5, unit=2)], [stock(5, company=2)], [stock(5, company=None)], [], [stock(2), stock(2, place=7)], None):
        assert offered(short(), free=free) == []
    assert offered(short(), free=[stock(2), stock(1)]) == [("S001", [(3.0, "Product 1", "Shelf 9")])]  # Two lots in one place.
    assert offered(short(), free=[stock(9), stock(3, place=8)])[0][1][0][2] == "Shelf 8"  # Where the delivery leaves from.
    # The one promised first gets it, once, and half an order doesn't leave.
    assert [n for n, _ in offered(short(1, 4), short(2, 2), free=[stock(5)])] == ["S002"] and len(offered(short(1, 4), short(2, 2), free=[stock(6)])) == 2
    both = order(1, 2, parcel(1, "confirmed", item(10, "confirmed", quantity=3), item(11, "confirmed", quantity=3)))
    assert offered(both, free=[stock(5)]) == [] and len(offered(both, free=[stock(6)])[0][1]) == 2


def test_free_stock_goes_before_another_orders_and_what_was_not_read_is_said():
    short, later = order(4, 5, parcel(4, "confirmed", item(40, "confirmed", quantity=3))), order(2, 20, parcel(2, "assigned", item(20, quantity=3)))
    told, brief = look({**short, "free": [stock(3)]}, later)
    why = found(brief)["odoo:orders_at_risk"]["why"]
    assert told["first"] == "free_stock" and told["moves"] == [] and [(o["kind"], o["advice_only"]) for o in told["options"]] == [("no_change", False), ("free_stock", True)]
    assert why.startswith("1 order could use stock that isn't set aside for anyone, such as 3 of Product 1 in Shelf 9 for S004. ") and "What each choice costs isn't known here." in why and "couldn't be read" not in why
    none = look({**short, "free": []})[1]
    assert "For 1 order no free stock and no later order's stock would cover it, so you could agree a new date" in found(none)["odoo:orders_at_risk"]["why"]
    told, brief = look({**short, "free": None}, later)
    assert told["first"] == "move_stock" and "Stock that isn't set aside couldn't be read" in found(brief)["odoo:orders_at_risk"]["why"]


@pytest.mark.parametrize(("line", "free"), [
    (item(40, "confirmed", quantity=3), [stock(2), stock(2, place=7)]), (item(40, "partially_available", quantity=10), [stock(5)]), (item(40, "confirmed", quantity=2, unit=12), [stock(100)])])
def test_free_stock_that_may_be_enough_is_looked_at_before_a_new_date(line, free):
    told, brief = look({**order(4, 5, parcel(4, "confirmed", line)), "free": free})
    why = found(brief)["odoo:orders_at_risk"]["why"]
    assert told["first"] == "look_at_stock" and told["free"] == [] and [(o["kind"], o["advice_only"]) for o in told["options"]] == [("no_change", False), ("look_at_stock", True)]
    assert why.startswith("For 1 order there is some free stock, but no one place shows enough of it in the same unit and company.") and "no free stock" not in why and "you could agree a new date" not in why


def test_free_stock_of_only_one_of_two_products_does_not_help():
    both = order(4, 5, parcel(4, "confirmed", item(40, "confirmed", quantity=3), item(41, "confirmed", product=2, quantity=3)))
    told, brief = look({**both, "free": [stock(100)]})
    assert told["first"] == "new_date" and "no free stock and no later order's stock would cover it" in found(brief)["odoo:orders_at_risk"]["why"]


def test_stock_already_offered_to_another_order_is_not_free_any_more_and_a_part_that_was_not_read_is_said():
    short = lambda n, promised: order(n, promised, parcel(n, "confirmed", item(n * 10, "confirmed", quantity=3)))  # noqa: E731
    told, _ = look({**short(1, 2), "free": [stock(3)]}, {**short(2, 4), "free": [stock(3)]})
    assert {o["kind"]: [x["id"] for x in o["orders"]] for o in told["options"]} == {"no_change": [], "free_stock": ["1"], "new_date": ["2"]}
    told, brief = look({**short(1, 2), "free": [stock(3)]}, {**short(2, 4), "free": None})
    assert told["free_unread"] == "some" and "Stock that isn't set aside couldn't be read for some of them." in found(brief)["odoo:orders_at_risk"]["why"]


@pytest.mark.parametrize("failure", [odoo.OdooAPIError("Access Denied"), httpx.ReadTimeout("slow"), httpx.ConnectError("gone"), ValueError("not JSON")])
def test_free_stock_is_asked_for_only_where_an_order_waits_and_its_refusal_costs_only_that(monkeypatch, failure):
    asked, rows = [], {"sale.order": [{**order(n, 5), "picking_ids": [n]} for n in (1, 2)], "sale.order.line": [], "stock.picking": [parcel(1, "confirmed"), parcel(2)],
                       "stock.move": [{**item(10, "confirmed", product=5), "picking_id": [1, "OUT"]}, {**item(20), "picking_id": [2, "OUT"]}]}

    def answer(_base, _service, _method, args):
        asked.append((args[3], args[5][0]))
        if args[3] == "stock.quant" and rows.get("stock.quant") is None:
            raise failure
        return rows[args[3]]

    monkeypatch.setattr(odoo, "_jsonrpc", answer)
    read = lambda **more: odoo.list_promised_orders("https://x.odoo.test", "db", 7, "key", **more)["orders"]  # noqa: E731
    week = {"promised_from": "2027-01-01", "promised_to": "2027-01-31"}
    assert [o.get("free", "-") for o in read(**week)] == [None, "-"]
    rows["stock.quant"] = [stock(3, product=5)]
    assert [o.get("free", "-") for o in read(**week)] == [rows["stock.quant"], "-"]
    assert asked[-1] == ("stock.quant", [["product_id", "in", [5]], ["location_id.usage", "=", "internal"], ["owner_id", "=", False]])
    asked.clear()
    assert read(order_id=1) and "stock.quant" not in [m for m, _ in asked]  # Looking at one order again doesn't ask.
    rows["stock.move"][0]["state"] = "assigned"
    assert read(**week) and "stock.quant" not in [m for m, _ in asked]


def test_what_is_put_first_and_that_all_of_it_is_advice():
    ready, short, later = order(1, -3, parcel(1)), order(4, 5, parcel(4, "confirmed", item(40, "confirmed", quantity=3))), order(2, 20, parcel(2, "assigned", item(20, quantity=3)))
    kinds = lambda *orders: (lambda t: (t["first"], [(o["kind"], o["advice_only"], [x["id"] for x in o["orders"]]) for o in t["options"]]))(look(*orders)[0])  # noqa: E731
    assert kinds(ready, short, later) == ("send_first", [("no_change", False, []), ("send_first", True, ["1"]), ("move_stock", True, ["4"])])
    assert kinds(short, later)[0] == "move_stock" and kinds(short) == ("new_date", [("no_change", False, []), ("new_date", True, ["4"])]) and kinds(later) == ("no_change", [("no_change", False, [])])
    why = found(look(short, later)[1])["odoo:orders_at_risk"]["why"]
    assert why.startswith("1 order could use stock set aside for a later one, such as 3 of Product 1 from S002 for S004. That may make the later one late.")


def test_each_kind_of_waiting_gets_its_own_words():
    say = lambda *orders: found(look(*orders)[1])["odoo:orders_at_risk"]["why"]  # noqa: E731
    step = order(1, -3, parcel(1, "waiting", item(10, "waiting")), parcel(2, "confirmed", item(20, "waiting"), way="internal"))
    assert say(step).startswith("1 order waits for an earlier step, such as picking, or has no delivery planned.") and "stock set aside" not in say(step)
    half = order(1, -3, parcel(1, "assigned"), parcel(2, "confirmed", item(20, "confirmed", product=5)))
    assert "For 1 order no later order has stock set aside that would cover it" in say(half) and "couldn't be read" in say(half) and "1 order has a part that could go now." in say(half)
    some = order(1, 2, parcel(1, "confirmed", item(10, "partially_available", quantity=10)))
    assert "up to 10 of Product 1" in say(some, order(2, 20, parcel(2, "assigned", item(20, quantity=10))))


@pytest.mark.parametrize("parcels", [[parcel(1, "done", way="internal"), parcel(2, "cancel")], [parcel(1, "done", way="internal")], [parcel(1, way="incoming")]])
def test_an_order_nothing_of_was_sent_is_listed_whatever_its_steps_say(parcels):
    told, brief = look(order(1, -3, *parcels, left=[(1, 0)]))
    assert reasons(told) == {"1": ["past"]} and "waits for an earlier step, such as picking, or has no delivery planned" in found(brief)["odoo:orders_at_risk"]["why"]


def test_two_accounts_with_the_same_numbers_keep_their_own_advice():
    one = book(order(1, 2, parcel(1, "confirmed", item(10, "confirmed"))), order(2, 20, parcel(2)))
    two = book(order(1, 2, parcel(1, "confirmed", item(10, "confirmed", product=9))), connector="c-2")
    told = investigate_deliveries([one, two], now=NOW)
    assert {o["kind"]: o["orders"] for o in told["options"]} == {"no_change": [], "move_stock": [{"id": "1", "connector": "c-odoo"}], "new_date": [{"id": "1", "connector": "c-2"}]}


@pytest.mark.parametrize(("case", "went"), [
    (lambda: order(1, -10, parcel(1, "done", sent=-12), parcel(2, way="dropship")), "late"),  # The supplier hasn't sent its part.
    (lambda: order(1, -10, parcel(1, "done", sent=-12), parcel(2, "done", sent=-3, way="dropship")), "late"),
    (lambda: order(1, -10, parcel(1, "done", sent=-12), parcel(2, "cancel")), "part"),
    (lambda: order(1, -10, parcel(1, "done", sent=-12), left=[(1, 1), (2, 0)]), "part"),  # A line in it was cancelled.
    (lambda: order(1, -10, parcel(1, "done", sent=-12), left=[(5, 3)]), "part"),
    (lambda: order(1, -10, parcel(1, way="internal")), "late"), (lambda: order(1, -10), "late"),  # Nothing has left, whatever is planned.
    (lambda: order(1, -10, parcel(1, "done", sent=-12), parcel(2, "done", sent=-3, way="incoming"), left=[(1, 0)]), "unknown"),  # Something came back.
    (lambda: order(1, -10, parcel(1, "done", sent=-12), left=[(0, 0)]), "unknown"), (lambda: order(1, -10, left=[(1, 1)]), "unknown"),
    (lambda: order(1, -10, parcel(1, "done", way="internal"), parcel(2, "cancel"), left=[(1, 0)]), "late"),  # Picked, and never sent.
    (lambda: order(1, -10, parcel(1, "done", way="internal"), left=[(1, 0)]), "late"),
    (lambda: order(1, -10, parcel(1, "done", sent=-12), left=[(1, 0)]), "unknown"),  # The two don't agree.
    (lambda: order(1, -10, parcel(1, "cancel")), "cancelled")])
def test_in_time_means_all_of_it_left(case, went):
    """Beside another that left in time, so that there is a share to give."""
    last = look(case(), order(2, -10, parcel(2, "done", sent=-12)), earlier=kept((1, -10), (2, -10)))[0]["last"]
    assert last["in_time"] == 1 and last[went] == 1 and last["counted"] == (1 if went == "cancelled" else 2)


def test_cancelled_orders_are_no_failure_and_one_already_late_stays_late():
    gone = [order(n, -10, parcel(n, "cancel"), state="cancel") for n in (1, 2)]
    told, brief = look(*gone, earlier=kept((1, -10), (2, -10)))
    assert told["last"] is None and not [m for m in brief["metrics"] if m["id"] == "odoo:sent_in_time"]
    earlier = kept((1, -70), (2, -10))
    earlier["due"][0]["reasons"] = ["past"]
    _, brief = look(order(2, -10, parcel(2, "done", sent=-12)), order(3, 5, parcel(3)), earlier=earlier)
    assert figure(brief, "odoo:sent_in_time")["value"] == 0.5  # The first is too old to be read, and was late when it was listed.


def kept(*due, connector="c-odoo"):
    return {"definition": DEFINITION, "from": (NOW - timedelta(days=35)).isoformat(), "to": (NOW - timedelta(days=5)).isoformat(),
            "due": [{"id": str(n), "connector": connector, "due": (NOW + timedelta(days=d)).isoformat()} for n, d in due]}


def test_the_same_orders_are_counted_by_the_date_first_promised():
    orders = [order(1, -10, parcel(1, "done", sent=-11)), order(2, 20, parcel(2, "done", sent=-2)), order(3, 20, parcel(3)), order(4, -10, parcel(4, "done", sent=-12), parcel(5, "done", sent=-6)),
              order(5, -10, parcel(6), state="cancel"), order(6, -10, parcel(7, "done")), order(8, -10, parcel(8, "done", sent=-9.5)), order(9, -10, parcel(9, "done", sent=-3))]
    earlier = kept(*((n, -10) for n in range(1, 9)))
    told, brief = look(*orders, earlier=earlier)
    # In time: 1 and 8. Late: 2 and 3, whose dates were moved to next month; and 4, whose last part left late. 5 was cancelled. 6 has no date for leaving, and 7 is gone. 9 wasn't listed.
    assert told["last"] == {"in_time": 2, "late": 3, "part": 0, "cancelled": 1, "unknown": 2, "total": 8, "counted": 7, "from": earlier["from"], "to": earlier["to"], "how": "same_orders"}
    m = figure(brief, "odoo:sent_in_time")
    assert m["value"] == 0.286 and m["meaning"] == "2 of 7 that were due. 3 late, 2 couldn't be told. 1 more was cancelled. It doesn't say when they arrived."
    assert look(*orders, earlier=kept((1, -10), connector="c-other"))[0]["last"]["how"] == "order_system"  # Of an account that's gone.
    told, brief = look(order(9, 5, parcel(9)), earlier=kept((1, -10), (2, -10)))
    assert told["last"] is None and "How 2 orders due before went couldn't be told." in brief["limits"]
    assert look(*orders, earlier=earlier, complete=False)[0]["last"] is None
    told, brief = look(*orders)
    assert told["last"]["how"] == "order_system" and told["last"]["late"] == 2 and any("can't be seen" in x for x in brief["limits"])  # The moved ones don't show.


def test_nothing_is_said_when_it_cannot_be_read_and_a_removed_app_takes_its_orders():
    gone = [Reading("odoo", "Odoo", "operations", "orders", None, reason="It didn't answer.")]
    told = investigate_deliveries(gone, now=NOW)
    brief = assess(gone, now=NOW, deliveries=told)
    assert told["state"] == "couldnt_check" and not brief["metrics"] and "Odoo couldn't be read: It didn't answer." in brief["limits"]
    assert investigate_deliveries([], now=NOW) is None and look()[1]["metrics"] == []
    _, brief = look(order(1, -3, parcel(1)))
    left = without_removed_apps(brief, {"c-hubspot"})
    two = [book(order(1, -3, parcel(1))), book(order(1, -4, parcel(1)), connector="c-2")]
    two[1].app = "odoo-2"
    left = without_removed_apps(assess(two, now=NOW, deliveries=investigate_deliveries(two, now=NOW)), {"c-odoo"})
    assert "deliveries" not in left and not left["metrics"] and not left["findings"]
    left = without_removed_apps(brief, {"c-hubspot"})
    assert "deliveries" not in left and "S001" not in json.dumps(left) and not any("when it arrived" in x for x in left["limits"])


@pytest.mark.parametrize("change", [{"commitment_date": False}, {"state": "odd"}, {"deliveries": None}, {"goods": None}, {"goods": [{"product_uom_qty": 1}]}, {"deliveries": [{"id": 1}]}, {"deliveries": [parcel(1, "assigned", {"id": 1, "state": "assigned"})]}])
def test_an_order_that_does_not_make_sense_is_not_guessed(change):
    assert reads._odoo({**order(1, 5, parcel(1)), **change}) is None


def test_it_is_read_through_the_products_own_read_in_parts(monkeypatch):
    """The whole path: the connected app, the read anyone's agent would use, and what is asked of Odoo."""
    every = [order(n, 5 if n % 2 else -20) for n in range(1, 131)]
    asked = []

    def answer(base, service, method, args):
        model, verb, (domain,), more = args[3], args[4], args[5], args[6]
        asked.append((model, verb, domain))
        if model == "sale.order":
            return [{**{k: v for k, v in o.items() if k not in ("deliveries", "goods")}, "picking_ids": [o["id"]]} for o in every[more["offset"]:more["offset"] + more["limit"]]]
        ids = next(c[2] for c in domain if c[1] == "in")
        if model == "sale.order.line":
            return [every[i - 1]["goods"][0] for i in ids]
        return [{k: v for k, v in parcel(i, "assigned").items() if k != "items"} for i in ids] if model == "stock.picking" else [{**item(i * 10), "picking_id": [i, "OUT"]} for i in ids]

    monkeypatch.setattr(odoo, "_jsonrpc", answer)
    monkeypatch.setattr("app.services.odoo_tools._odoo_session", lambda *_: ("c-odoo", "https://x.odoo.test", "db", 7, "key"))
    got = []
    real = reads.read_business
    monkeypatch.setattr(reads, "read_business", lambda *a, **k: got.append(real(*a, **k)) or got[-1])
    company(monkeypatch, {"odoo": {}})
    r = next(r for r in got[0][0] if r.app == "odoo")
    assert r.rows is not None, r.reason
    assert len(r.rows) == 130 and r.complete and all(o["deliveries"][0]["items"] for o in r.rows)
    assert {verb for _, verb, _ in asked} == {"search_read"} and ["qty_delivered_method", "=", "stock_move"] in asked[1][2] and all(o["left"] == "none" for o in r.rows)
    assert [c[:2] for c in asked[0][2]] == [["state", "in"], ["commitment_date", ">="], ["commitment_date", "<="]]
    from app.services.odoo_tools import ODOO_TOOL_EXECUTORS
    from app.services.tool_types import ToolValidationError
    with pytest.raises(ToolValidationError):
        ODOO_TOOL_EXECUTORS["odoo.sales.orders.promised"](SimpleNamespace(settings=SimpleNamespace(disable_connectors=False), connector_id=None), {"promised_from": "soon", "promised_to": "2027-01-01"})


def test_the_worker_uses_its_own_workspaces_list_and_a_failure_costs_only_this():
    class Sweeps(Db):
        def table(self, name):
            query = super().table(name)
            query.lte = lambda *_: query
            return query

    rows = [book(order(1, 20, parcel(1, "done", sent=-2)))]
    row = {"status": "completed", "created_at": (NOW - timedelta(days=35)).isoformat(), "deliveries": kept((1, -10))}
    mine, theirs = Sweeps(intelligence_overview_sweeps=[{**row, "org_id": ORG}]), Sweeps(intelligence_overview_sweeps=[{**row, "org_id": "another"}])
    told = lambda db, some=rows: worker._deliveries(db, SimpleNamespace(outcome_learning_handler_enabled=False), ORG, some, NOW)  # noqa: E731
    assert told(mine)["last"]["late"] == 1 and told(theirs)["last"] is None
    mine.down.add("intelligence_overview_sweeps")
    assert told(mine)["text"] == ["Your promised orders couldn't be worked out this time."] and told(mine, []) is None


def listed(days_ago, *due, reasons=(), ordered=1):
    """A list an earlier briefing kept: each order with the date promised for it then, in days from now."""
    made = NOW - timedelta(days=days_ago)
    return {"created_at": made.isoformat(), "deliveries": {"definition": DEFINITION, "from": made.isoformat(), "to": (made + timedelta(days=30)).isoformat(),
            "due": [{"id": str(n), "connector": "c-odoo", "due": (NOW + timedelta(days=d)).isoformat(), "reasons": list(reasons), "ordered": ordered} for n, d in due]}}


def after(rows, *orders):
    earlier, first = first_listed(rows, NOW)
    books = [book(*orders)]
    told = investigate_deliveries(books, now=NOW, earlier=earlier, first=first)
    return told, assess(books, now=NOW, deliveries=told)


def test_a_briefing_made_after_a_promise_moved_does_not_hide_the_move():
    sent = order(1, -20, parcel(1, "done", sent=-22))  # First promised for 35 days ago, moved to 20 days ago, and sent between.
    two = [listed(37, (1, -20)), listed(40, (1, -35))]
    assert after(two[1:], sent)[0]["last"]["late"] == after(two, sent)[0]["last"]["late"] == 1 and after(two[:1], sent)[0]["last"]["in_time"] == 1
    # Moved so far that the newer list doesn't have it, it's still counted by the first date.
    assert after([listed(33, (2, -20)), listed(40, (1, -10))], order(1, 20, parcel(1)), order(2, -20, parcel(2, "done", sent=-21)))[0]["last"] | {"from": 0, "to": 0} == {
        "in_time": 1, "late": 1, "part": 0, "cancelled": 0, "unknown": 0, "total": 2, "counted": 2, "from": 0, "to": 0, "how": "same_orders"}
    # Promised for an earlier date later on: what was said first still decides.
    assert after([listed(37, (1, -30)), listed(40, (1, -20))], order(1, -30, parcel(1, "done", sent=-22)))[0]["last"]["in_time"] == 1
    assert first_listed([{"deliveries": {**listed(40, (1, -35))["deliveries"], "definition": {"version": 1}}}], NOW) == (None, {})


def test_an_order_cut_down_or_late_in_any_list_is_not_in_time():
    rest = order(2, -20, parcel(2, "done", sent=-21))
    went = lambda *rows, now=(6, 6): after(list(rows), order(1, -20, parcel(1, "done", sent=-22), left=[now]), rest)[0]["last"]  # noqa: E731
    assert went(listed(40, (1, -20), (2, -20), ordered=1))["in_time"] == 2 and went(listed(40, (1, -20), ordered=10), listed(41, (2, -20)))["unknown"] == 1
    assert went(listed(37, (1, -20), (2, -20), reasons=["past"]), listed(40, (1, -20), (2, -20)))["late"] == 2


def test_what_was_first_promised_is_still_known_when_the_first_list_is_too_old_to_be_read(monkeypatch):
    monkeypatch.setattr(worker, "_kept_lists", lambda _c, _o, _p, now, days: [r for r in kept_rows if r["created_at"] >= (now - timedelta(days=days)).isoformat()])
    told = lambda *orders: worker._deliveries(None, SimpleNamespace(outcome_learning_handler_enabled=False), ORG, [book(*orders)], NOW)["last"]  # noqa: E731
    went = order(1, -10, parcel(1, "done", sent=-12), left=[(2, 2)])
    newer = [listed(31, (1, -10)), listed(44, (1, -10))]
    kept_rows = [*newer, listed(52, (1, -25), ordered=2)]
    assert told(went)["late"] == 1  # Too old to be counted again itself, and it still says what was promised.
    kept_rows = [*newer, listed(130, (1, -25))]
    assert told(went)["in_time"] == 1  # Nothing that can be read says otherwise.
    # A list carries it on: made by looking at the order while the first list could still be read.
    (one,) = after([listed(5, (1, 2), ordered=9)], order(1, 20, parcel(1, planned=24)))[0]["due"]
    assert one["first"] == {"due": (NOW + timedelta(days=2)).isoformat(), "ordered": 9, "past": False}
    for first, left, state in (({"due": (NOW + timedelta(days=-25)).isoformat(), "ordered": 2, "past": False}, [(2, 2)], "late"), ({"due": (NOW + timedelta(days=-10)).isoformat(), "ordered": 9, "past": False}, [(2, 2)], "unknown"),
                               ({"due": (NOW + timedelta(days=-10)).isoformat(), "ordered": 2, "past": True}, [(2, 2)], "late")):
        row = listed(31, (1, -10), (2, -10))
        row["deliveries"]["due"][0]["first"] = first
        kept_rows = [row]
        assert told(order(1, -10, parcel(1, "done", sent=-12), left=left), order(2, -10, parcel(2, "done", sent=-12))) | {"from": 0, "to": 0} == {"in_time": 1, "late": 0, "part": 0, "cancelled": 0, "unknown": 0, "total": 2, "counted": 2, "from": 0, "to": 0, "how": "same_orders", state: 1}


def test_an_order_whose_promise_was_moved_is_said_and_not_planned_for_the_new_date():
    late = order(1, 10, parcel(1, planned=14))
    told, brief = after([listed(5, (1, 2))], late)
    (one,) = told["due"]
    assert one["first_due"] == (NOW + timedelta(days=2)).isoformat() and "bring" not in one and told["first"] == "send_first"
    assert "1 order was promised for an earlier date before. It counts by that one later." in brief["limits"]
    (one,) = after([listed(5, (1, 10))], late)[0]["due"]
    assert "first_due" not in one and one["bring"]["delivery"] == "1"
    assert "bring" not in after([listed(5, (1, 10), ordered=3)], late)[0]["due"][0]  # Less than was first listed: it couldn't be told how that went.


@pytest.mark.parametrize("o", [
    order(1, 10, parcel(1, planned=10.5)), order(1, -1, parcel(1, planned=4)), order(1, 10, parcel(1, "confirmed", item(10, "confirmed"), planned=14)),
    order(1, 10, parcel(1, "assigned", item(10), item(11, "partially_available"), planned=14)), order(1, 10, parcel(1, planned=14), parcel(2, planned=14)),
    order(1, 10, parcel(1, planned=14), parcel(2, "waiting", way="internal")), order(1, 10, parcel(1, planned=14, way="dropship")), order(1, 10, parcel(1)),
    order(1, 10, parcel(1, planned=14), left=[(5, 0)]), order(1, 10, parcel(1, planned=14), left=[(1, 0)]), order(1, 10, parcel(1, "assigned", item(10, product=7), planned=14), left=[(2, 0)]),
], ids=["a-day-is-fine", "its-date-has-come", "no-goods", "some-goods", "two-deliveries", "picking-first", "the-supplier-sends-it", "no-date", "more-is-ordered", "less-is-ordered", "something-else-is-ordered"])
def test_only_a_delivery_that_is_ready_and_planned_too_late_is_offered(o):
    assert to_bring_forward(reads._odoo(o), NOW) is None


def test_what_is_still_to_send_is_what_has_to_be_in_it():
    two = order(1, 10, parcel(1, "done", item(10, "done", quantity=3), sent=-1), parcel(2, "assigned", item(20, quantity=0.1), item(21, quantity=0.2), planned=14), left=[(3.3, 3)])
    assert to_bring_forward(reads._odoo(two), NOW) | {"planned": 0} == {"delivery": "2", "planned": 0, "ordered": "3.3", "goods": "0.1 Units of Product 1, 0.2 Units of Product 1"}
    many = order(1, 10, parcel(1, "assigned", item(10, quantity=1234567.5), planned=14))
    assert to_bring_forward(reads._odoo(many), NOW)["goods"] == "1234567.5 Units of Product 1"


def test_checked_results_can_put_another_choice_first_and_it_says_so():
    late, ready = order(1, 10, parcel(1, planned=14)), order(2, -3, parcel(2))

    def told(results):
        asked = []
        found_ = investigate_deliveries([book(late, ready)], now=NOW, rank=lambda some: asked.append(some) or [{**o, "past_results_used": results} for o in sorted(some, key=lambda o: o["kind"] != "no_change" if results else -o["confidence"])])
        assert {o["kind"]: o.get("play_key") for o in asked[0]} == {"no_change": None, "plan_earlier": "deliveries_plan_earlier", "send_first": None}
        return found_, found(assess([book(late, ready)], now=NOW, deliveries=found_))["odoo:orders_at_risk"]["why"]

    (usual, why), (changed, left) = told(False), told(True)
    assert usual["first"] == "plan_earlier" and usual["models"][0]["changed"] is False and "can be asked for from here" in why
    assert changed["first"] == "no_change" and changed["models"][0] == {"name": "recommendation_ranker", "state": "used", "changed": True, "why": "Results of earlier choices here, checked at their source, had a say."}
    assert left.startswith("Earlier results here don't speak for stepping in, so leaving it comes first.") and "can be asked for from here" not in left
