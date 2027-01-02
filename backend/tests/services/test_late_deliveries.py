"""Promised orders in Analyze my business: labelled made-up orders, and what may and may not be said of each."""
from __future__ import annotations

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.connectors import odoo
from app.services import business_assessment_reads as reads
from app.services import intelligence_overview_sweep_worker as worker
from app.services.business_assessment import Reading, assess, without_removed_apps
from app.services.late_deliveries import DEFINITION, investigate_deliveries
from tests.services.test_business_assessment import NOW, ORG, Db, company, figure, found


def at(days): return (NOW + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")  # As Odoo writes a date: in UTC, without saying so.


def item(n, state="assigned", *, product=1, quantity=2, unit=1):
    return {"id": n, "product_id": [product, f"Product {product}"], "product_uom_qty": quantity, "product_uom": [unit, "Units"], "state": state}


def parcel(n, state="assigned", *items, planned=None, sent=None, place=8, way="outgoing"):
    return {"picking_type_code": way, "id": n, "name": f"OUT/{n}", "state": state, "scheduled_date": at(planned) if planned is not None else False, "date_done": at(sent) if sent is not None else False,
            "location_id": [place, "Stock"], "items": list(items) or [item(n * 10, "done" if state == "done" else "assigned")]}


def order(n, promised, *parcels, state="sale", left=None):
    """``left`` is what was ordered and what left, line by line. As its deliveries say, when it isn't given."""
    lines = left or [(1, int(p["state"] == "done")) for p in parcels if p["picking_type_code"] in ("outgoing", "dropship")] or [(1, 0)]
    return {"goods": [{"id": k, "order_id": [n, "S"], "product_uom_qty": wanted, "qty_delivered": sent} for k, (wanted, sent) in enumerate(lines)], "id": n, "name": f"S{n:03}", "partner_id": [n, f"Company {n}"], "amount_total": 100 * n, "currency_id": [1, "USD"], "state": state, "date_order": at(-90),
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
    assert "This is advice: Gravitre can't carry it out in this app." in f["why"]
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
    assert "For 1 order no later order has stock set aside that would cover it" in say(half) and "1 order has a part that could go now." in say(half)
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
    assert worker._deliveries(mine, ORG, rows, NOW)["last"]["late"] == 1 and worker._deliveries(theirs, ORG, rows, NOW)["last"] is None
    mine.down.add("intelligence_overview_sweeps")
    assert worker._deliveries(mine, ORG, rows, NOW)["text"] == ["Your promised orders couldn't be worked out this time."] and worker._deliveries(mine, ORG, [], NOW) is None
