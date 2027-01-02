"""Read-only records for Analyze my business, through the same governed reads Plays use to check their results.

Each read is limited, rate limited and audited, and says whether it got everything. Nothing is written to an app.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from time import monotonic
from typing import Any

from app.connectors.constants import normalize_environment_name
from app.connectors.repository import get_connector
from app.core.logging import get_logger
from app.services.business_assessment import SIGN_IN, WINDOW_DAYS, Reading, moment, number

logger = get_logger(__name__)
ACTOR = "business-assessment"
MAX_ROWS = 1000
MAX_PAGES = 10
MAX_SECONDS = 900  # Well inside the 30 minutes after which a running analysis is taken for a stopped one.
MAX_APPS = 25
OFF = {"inactive", "disconnected", "disabled", "paused"}
UNREADABLE = "Its records came in a form this can't read."
NOT_COUNTED: dict[str, Any] = {}  # A record left out on purpose, such as a draft. None means it couldn't be understood.
NO_CENTS = {"BIF", "CLP", "DJF", "GNF", "JPY", "KMF", "KRW", "MGA", "PYG", "RWF", "UGX", "VND", "VUV", "XAF", "XOF", "XPF"}


Page = tuple[list[Any] | None, dict[str, Any] | None, bool]  # Its rows (None when the answer has no list), what to ask for next, all read.


@dataclass(frozen=True)
class Source:
    vendor: str
    label: str
    area: str
    kind: str
    action: str
    params: Callable[[datetime], dict[str, Any]]
    page: Callable[[Any, dict[str, Any]], Page]
    row: Callable[[dict[str, Any]], dict[str, Any] | None]
    newest_first: bool = False
    old_open_known: bool = True
    note: str | None = None
    total: Callable[[Any], Any] = lambda _: None  # How many the app says there are, when it says.
    plain: tuple[Callable[[datetime], dict[str, Any]], ...] = ()  # What to ask for, in turn, when the app has no such field.


def _since(now: datetime) -> str:
    return (now - timedelta(days=2 * WINDOW_DAYS)).strftime("%Y-%m-%d")


def _rows(data: Any, *keys: str) -> list[Any] | None:
    for key in keys:
        data = data.get(key) if isinstance(data, dict) else None
    return data if isinstance(data, list) else None


def _currency(value: Any) -> str | None:
    return str(value).strip().upper() or None if value else None


# Where HubSpot says a deal first came from. Direct visits and imports don't tell, so they have no campaign.
_UNPAID = {"REFERRALS": "Referrals", "ORGANIC_SEARCH": "Organic search", "SOCIAL_MEDIA": "Organic social", "EMAIL_MARKETING": "Email", "AI_REFERRALS": "AI referrals"}


def _hubspot_campaign(p: dict[str, Any]) -> dict[str, Any]:
    """The campaign HubSpot itself recorded. ``free`` only where HubSpot names a source that isn't an ad."""
    source = str(p.get("hs_analytics_source") or "").upper()
    if source in ("PAID_SEARCH", "PAID_SOCIAL"):
        return {"campaign": p.get("hs_analytics_source_data_1" if source == "PAID_SEARCH" else "hs_analytics_source_data_2") or None, "free": False}
    return {"campaign": _UNPAID.get(source), "free": source in _UNPAID}


def _hubspot(d: dict[str, Any]) -> dict[str, Any] | None:
    p = d.get("properties") or {}
    shut, won = (str(p.get(k) or "").lower() for k in ("hs_is_closed", "hs_is_closed_won"))
    if shut not in {"true", "false"}:
        return None
    close = moment(p.get("closedate"))
    return {"id": str(d.get("id")), "name": p.get("dealname"), "amount": number(p.get("amount")), "currency": _currency(p.get("deal_currency_code")) or "",
            "state": "open" if shut == "false" else "won" if won == "true" else "lost", "due": close, "closed": close if shut == "true" else None,
            "created": moment(p.get("createdate")), **_hubspot_campaign(p)}


def _salesforce(d: dict[str, Any]) -> dict[str, Any] | None:
    close, shut, campaign = moment(d.get("CloseDate")), d.get("IsClosed"), d.get("Campaign") or {}
    if not isinstance(shut, bool):
        return None
    return {"id": d.get("Id"), "name": d.get("Name"), "amount": number(d.get("Amount")), "currency": _currency(d.get("CurrencyIsoCode")) or "",
            "customer": (d.get("Account") or {}).get("Name"), "state": "open" if not shut else "won" if d.get("IsWon") is True else "lost",
            "due": close, "closed": close if shut else None, "created": moment(d.get("CreatedDate")),
            "campaign": campaign.get("Name"), "free": campaign.get("Type") in {"Partners", "Referral Program"}}  # Accounts name their own types; any other may have cost money.


def _pipedrive(d: dict[str, Any]) -> dict[str, Any] | None:
    state = str(d.get("status") or "")
    if state not in {"open", "won", "lost"}:
        return NOT_COUNTED if state == "deleted" else None
    return {"id": str(d.get("id")), "name": d.get("title"), "amount": number(d.get("value")), "currency": _currency(d.get("currency")) or "",
            "customer": d.get("org_name"), "state": state, "due": moment(d.get("expected_close_date")), "created": moment(d.get("add_time")), "campaign": None, "free": False,
            "closed": moment(d.get("won_time") or d.get("lost_time") or d.get("close_time"))}


def _stripe(i: dict[str, Any]) -> dict[str, Any] | None:
    currency = _currency(i.get("currency"))
    unit = 1 if currency in NO_CENTS else 100
    status = str(i.get("status") or "")
    if status in {"draft", "void", "deleted"}:
        return NOT_COUNTED
    owed, total = number(i.get("amount_remaining")), number(i.get("total"))
    if not status or not currency or owed is None or total is None:
        return None
    return {"id": i.get("id"), "name": i.get("number") or i.get("id"), "customer": i.get("customer_name"), "currency": currency,
            "customer_id": _one_id(i.get("customer")), "plan": _one_id(i.get("subscription") or ((i.get("parent") or {}).get("subscription_details") or {}).get("subscription")), "amount": owed / unit, "total": total / unit,
            "state": "open" if status == "open" else "other", "paid": status == "paid", "created": moment(i.get("created")), "due": moment(i.get("due_date")),
            "renews": i.get("billing_reason") in (None, "subscription_cycle")}  # One for a change of plan isn't the renewal's own.


def _one_id(value: Any) -> str | None:
    """Stripe names another record by its ID, or sends the whole of it."""
    return (value.get("id") if isinstance(value, dict) else value) or None


def _subscription(s: dict[str, Any]) -> dict[str, Any] | None:
    """One customer's plan. Its period is on the plan in older answers and on each of its items in newer ones."""
    status, who = str(s.get("status") or ""), s.get("customer")
    if status in {"incomplete", "incomplete_expired"}:
        return NOT_COUNTED  # It never began.
    items = [i for i in (s.get("items") or {}).get("data") or [] if isinstance(i, dict)]
    first = min((i for i in items if moment(i.get("current_period_end"))), key=lambda i: moment(i["current_period_end"]), default={})  # type: ignore[arg-type,return-value]
    began, until = (moment(s.get(k) or first.get(k)) for k in ("current_period_start", "current_period_end"))
    created, trial_end = moment(s.get("start_date") or s.get("created")), moment(s.get("trial_end"))
    if not status or not s.get("id") or not _one_id(who) or not created or (until is None and status != "canceled"):
        return None
    currency = _currency(s.get("currency"))
    # Items on one plan can run for different times. Only those that end with the first are due with it.
    due = [i for i in items if not (ends := moment(i.get("current_period_end"))) or until is None or ends <= until + timedelta(days=1)]
    prices = [(number((i.get("price") or {}).get("unit_amount")), number(i.get("quantity", 1))) for i in due]
    known = bool(prices) and not (s.get("items") or {}).get("has_more") and all(p is not None and q is not None for p, q in prices)
    told = who if isinstance(who, dict) else {}
    leaves = moment(s.get("cancel_at"))
    return {"id": s["id"], "customer_id": _one_id(who), "name": told.get("name"), "email": str(told.get("email") or "").strip().lower() or None,
            "amount": sum(p * q for p, q in prices) / (1 if currency in NO_CENTS else 100) if known else None, "currency": currency,  # type: ignore[operator,misc]
            "state": {"active": "active", "trialing": "active", "past_due": "late", "unpaid": "late", "canceled": "ended"}.get(status, "other"),
            "began": began, "until": until, "ended": moment(s.get("ended_at") or s.get("canceled_at")), "created": created, "trial_now": status == "trialing",
            "trial": trial_end is not None and (began is None or began <= trial_end + timedelta(days=1)),
            "paused": bool(s.get("pause_collection")), "invoiced": s.get("collection_method") == "send_invoice",
            "leaving": s.get("cancel_at_period_end") is True or (leaves is not None and until is not None and leaves <= until)}


def _pair(value: Any, at: int = 0) -> Any:
    """Odoo names another record by its ID and name together, and says False for none."""
    return value[at] if isinstance(value, (list, tuple)) and len(value) > at else None


def _odoo(o: dict[str, Any]) -> dict[str, Any] | None:
    """An order with the date promised for it. Its lines say how much left, and its deliveries when."""
    promised, state = moment(o.get("commitment_date") or None), {"sale": "confirmed", "done": "confirmed", "cancel": "cancelled"}.get(str(o.get("state")))
    if not promised or not state or not o.get("id") or not isinstance(o.get("deliveries"), list) or not isinstance(o.get("goods"), list):
        return None
    goods = [(number(g.get("product_uom_qty")), number(g.get("qty_delivered"))) for g in o["goods"]]
    if any(None in g for g in goods):
        return None
    to_send: dict[str, float] = {}
    for g, (wanted, sent) in zip(o["goods"], goods, strict=True):
        if wanted > sent:  # type: ignore[operator]
            to_send[str(_pair(g.get("product_id")))] = to_send.get(str(_pair(g.get("product_id"))), 0) + wanted - sent  # type: ignore[operator]
    deliveries = []
    for d in o["deliveries"]:
        items = [{"id": f"{i.get('id')}", "product": _pair(i.get("product_id")), "product_name": str(_pair(i.get("product_id"), 1) or "a product"), "unit": _pair(i.get("product_uom")), "unit_name": str(_pair(i.get("product_uom"), 1) or "units"),
                  "quantity": number(i.get("product_uom_qty")), "state": str(i.get("state"))} for i in d.get("items") or []]
        if not d.get("state") or any(i["quantity"] is None for i in items):
            return None
        deliveries.append({"id": str(d.get("id")), "state": str(d["state"]), "way": str(d.get("picking_type_code")), "planned": moment(d.get("scheduled_date") or None), "sent": moment(d.get("date_done") or None), "place": _pair(d.get("location_id")), "company": _pair(d.get("company_id")), "items": items})
    free = None  # Not asked, or couldn't be read.
    if isinstance(o.get("free"), list):
        free = [{"product": _pair(q.get("product_id")), "unit": _pair(q.get("product_uom_id")), "place": _pair(q.get("location_id")), "place_name": str(_pair(q.get("location_id"), 1) or "stock"),
                 "company": _pair(q.get("company_id")), "quantity": had - kept} for q in o["free"] if (had := number(q.get("quantity"))) is not None and (kept := number(q.get("reserved_quantity"))) is not None]
    return {"id": str(o["id"]), "name": o.get("name") or str(o["id"]), "free": free, "customer": _pair(o.get("partner_id"), 1), "amount": number(o.get("amount_total")), "currency": _currency(_pair(o.get("currency_id"), 1)),
            "state": state, "promised": promised, "created": moment(o.get("date_order") or None), "deliveries": deliveries, "ordered": sum(wanted for wanted, _ in goods), "to_send": to_send,  # type: ignore[misc]
            "left": None if not any(wanted > 0 for wanted, _ in goods) else "all" if all(sent >= wanted for wanted, sent in goods) else "some" if any(sent > 0 for _, sent in goods) else "none"}  # type: ignore[operator]


def _odoo_page(d: Any, _: dict[str, Any]) -> Page:
    following = d.get("next_offset") if isinstance(d, dict) else None
    return _rows(d, "orders"), {"offset": following} if following else None, following is None


def _quickbooks(i: dict[str, Any]) -> dict[str, Any] | None:
    owed, total = number(i.get("Balance")), number(i.get("TotalAmt"))
    if owed is None or total is None:
        return None
    return {"id": i.get("Id"), "name": f"Invoice {i.get('DocNumber') or i.get('Id')}", "customer": (i.get("CustomerRef") or {}).get("name"),
            "currency": _currency((i.get("CurrencyRef") or {}).get("value")) or "", "amount": owed, "total": total,
            "state": "open" if owed > 0 else "other", "created": moment(i.get("TxnDate")), "due": moment(i.get("DueDate"))}


def _zendesk(t: dict[str, Any]) -> dict[str, Any] | None:
    if not t.get("status") or not moment(t.get("created_at")):
        return None
    return {"id": str(t.get("id")), "name": t.get("subject"), "created": moment(t.get("created_at")), "email": str(t.get("requester_email") or "").strip().lower() or None,
            "state": "other" if t.get("status") in {"solved", "closed", "deleted"} else "open"}


def _freshservice(t: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(t.get("status"), int) or not moment(t.get("created_at")):
        return None
    return {"id": str(t.get("id")), "name": t.get("subject"), "created": moment(t.get("created_at")), "state": "other" if t.get("status") in {4, 5} else "open"}


def _pagerduty(i: dict[str, Any]) -> dict[str, Any] | None:
    if not i.get("status") or not moment(i.get("created_at")):
        return None
    done = i.get("status") == "resolved"
    return {"id": i.get("id"), "name": i.get("title"), "created": moment(i.get("created_at")), "href": i.get("html_url"),
            "closed": moment(i.get("resolved_at") or i.get("last_status_change_at")) if done else None, "where": (i.get("service") or {}).get("summary")}


def _jira(i: dict[str, Any]) -> dict[str, Any] | None:
    f = i.get("fields") or {}
    if not moment(f.get("created")):
        return None
    return {"id": i.get("key") or i.get("id"), "name": f.get("summary"), "created": moment(f.get("created")), "closed": moment(f.get("resolutiondate"))}


def _google_ads(x: dict[str, Any]) -> dict[str, Any] | None:
    micros = number(x.get("cost_micros"))
    if not moment(x.get("date")):
        return None
    return {"id": None if x.get("campaign_id") is None else str(x["campaign_id"]), "name": x.get("campaign_name"), "day": moment(x.get("date")), "amount": None if micros is None else micros / 1_000_000,
            "currency": _currency(x.get("currency_code")) or "", "clicks": number(x.get("clicks")), "conversions": number(x.get("conversions"))}


def _greenhouse(j: dict[str, Any]) -> dict[str, Any] | None:
    if not j.get("status"):
        return None
    return {"id": str(j.get("id")), "name": j.get("name"), "state": str(j.get("status") or ""), "created": moment(j.get("opened_at") or j.get("created_at"))}


def _full(rows: list[Any] | None, limit: int) -> Page:
    return rows, None, rows is not None and len(rows) < limit


def _paged(rows: list[Any] | None, asked: dict[str, Any], limit: int = 100) -> Page:
    rows, _, whole = _full(rows, limit)
    return rows, None if whole else {"page": asked.get("page", 1) + 1}, whole


def _hubspot_page(d: Any, asked: dict[str, Any]) -> Page:
    rows, total = _rows(d, "results"), d.get("total") if isinstance(d, dict) else None
    if rows == [] and asked.get("after"):
        return rows, None, d.get("truncated") is False  # The list ended exactly at the page before; its total says whether that was all.
    if not rows and total != 0:
        return None, None, False  # HubSpot always says how many there are.
    return rows, {"after": d["after"]} if d.get("after") else None, d.get("truncated") is False


def _quickbooks_page(d: Any, _: dict[str, Any]) -> Page:
    got = d.get("queryResponse") if isinstance(d, dict) else None
    if isinstance(got, dict) and "Invoice" not in got and "Fault" not in got:  # With no invoices, QuickBooks leaves the list out.
        inner = got.get("QueryResponse", got)
        if isinstance(inner, dict) and not set(inner) - {"startPosition", "maxResults", "totalCount"} and not any(inner.values()) and ("QueryResponse" in got or inner):
            return [], None, True
    return _full(_rows(got, "Invoice"), MAX_ROWS)


def _freshservice_page(d: Any, asked: dict[str, Any]) -> Page:
    return _paged(_rows(d, "tickets"), asked)


def _stripe_page(d: Any, _: dict[str, Any], what: str = "invoices") -> Page:
    rows = _rows(d, what, "data")
    more = (d.get(what) or {}).get("has_more") if rows is not None else None
    return rows, {"starting_after": rows[-1].get("id")} if more and rows and isinstance(rows[-1], dict) else None, more is False


def _pipedrive_page(d: Any, asked: dict[str, Any]) -> Page:
    rows = [] if isinstance(d, dict) and d.get("success") is True and d.get("data") is None else _rows(d, "data")  # No deals come as null.
    more = ((d.get("additional_data") or {}).get("pagination") or {}).get("more_items_in_collection") if rows is not None else None
    whole = rows is not None and not more and (more is False or len(rows) < 100)
    return rows, None if whole or not rows else {"start": asked.get("start", 0) + len(rows)}, whole


def _pagerduty_page(d: Any, asked: dict[str, Any]) -> Page:
    rows = _rows(d, "incidents")
    more = d.get("more") if rows is not None else None
    return rows, {"offset": asked.get("offset", 0) + len(rows)} if more and rows else None, more is False


def _jira_page(d: Any, _: dict[str, Any]) -> Page:
    rows = _rows(d, "search", "issues")
    got = d["search"] if rows is not None else {}
    token = got.get("nextPageToken")
    return rows, {"next_page_token": token} if token else None, rows is not None and not token and got.get("isLast") is not False


def _salesforce_query(now: datetime, *, more: str = "") -> dict[str, Any]:
    return {"soql": f"SELECT Id, Name, Amount, CloseDate, CreatedDate, IsClosed, IsWon, Account.Name{more} FROM Opportunity "
                    f"WHERE IsClosed = false OR CloseDate >= {_since(now)} OR CreatedDate >= {_since(now)}T00:00:00Z LIMIT {MAX_ROWS}"}


SOURCES = (
    Source("hubspot", "HubSpot", "sales", "deals", "hubspot.deals.search",
           lambda now: {"max_records": 100, "properties": ["dealname", "amount", "deal_currency_code", "closedate", "hs_is_closed", "hs_is_closed_won", "createdate",
                                                              "hs_analytics_source", "hs_analytics_source_data_1", "hs_analytics_source_data_2"],
                        "filter_groups": [{"filters": [{"propertyName": "hs_is_closed", "operator": "EQ", "value": "false"}]},
                                          *({"filters": [{"propertyName": name, "operator": "GTE", "value": str(int((now - timedelta(days=2 * WINDOW_DAYS)).timestamp() * 1000))}]}
                                            for name in ("closedate", "createdate"))]},
           _hubspot_page, _hubspot, total=lambda d: d.get("total")),
    Source("salesforce", "Salesforce", "sales", "deals", "salesforce.query",
           lambda now: _salesforce_query(now, more=", CurrencyIsoCode, Campaign.Name, Campaign.Type"),
           lambda d, _: _full(_rows(d, "results", "records"), MAX_ROWS) if (d.get("results") or {}).get("done") is True else (_rows(d, "results", "records"), None, False),
           _salesforce, plain=(  # An account with one currency has no such field, and campaigns may be hidden from whoever connected it.
               lambda now: _salesforce_query(now, more=", Campaign.Name, Campaign.Type"), lambda now: _salesforce_query(now, more=", CurrencyIsoCode"), _salesforce_query)),
    Source("pipedrive", "Pipedrive", "sales", "deals", "pipedrive.deals.list", lambda _: {"limit": 100}, _pipedrive_page, _pipedrive),
    Source("stripe", "Stripe", "finance", "invoices", "stripe.invoices.list", lambda _: {"limit": 100}, _stripe_page, _stripe, newest_first=True),
    Source("stripe", "Stripe subscriptions", "customers", "subscriptions", "stripe.subscriptions.list", lambda _: {"limit": 100}, lambda d, asked: _stripe_page(d, asked, "subscriptions"), _subscription),
    Source("quickbooks", "QuickBooks", "finance", "invoices", "quickbooks.invoices.list", lambda _: {"limit": MAX_ROWS}, _quickbooks_page, _quickbooks),
    Source("zendesk", "Zendesk", "customers", "tickets", "zendesk.tickets.list", lambda _: {"limit": 100, "newest_first": True, "with_requester": True},
           lambda d, asked: _paged(_rows(d, "tickets"), asked), _zendesk, newest_first=True),
    Source("freshservice", "Freshservice", "engineering", "tickets", "freshservice.tickets.list", lambda now: {"updated_since": _since(now), "per_page": 100},
           _freshservice_page, _freshservice, newest_first=True, old_open_known=False,
           note=f"Only tickets changed in the last {2 * WINDOW_DAYS} days were read, so older open ones aren't counted."),
    Source("pagerduty", "PagerDuty", "engineering", "incidents", "pagerduty.incidents.list",
           lambda now: {"limit": 100, "since": _since(now), "until": now.strftime("%Y-%m-%dT%H:%M:%SZ")}, _pagerduty_page, _pagerduty),
    Source("jira", "Jira", "engineering", "issues", "jira.issues.search",
           lambda now: {"jql": f'created >= "{_since(now)}" OR resolutiondate >= "{_since(now)}" ORDER BY created DESC',
                        "fields": ["summary", "created", "resolutiondate"], "limit": 100}, _jira_page, _jira, newest_first=True),
    Source("google_ads", "Google Ads", "marketing", "ads", "googleads.reports.performance",
           lambda now: {"start_date": _since(now), "end_date": now.strftime("%Y-%m-%d"), "limit": MAX_ROWS}, lambda d, _: _full(_rows(d, "rows"), MAX_ROWS), _google_ads, newest_first=True),
    # Far enough back for the orders an earlier briefing listed, and ahead for one whose date was moved.
    Source("odoo", "Odoo", "operations", "orders", "odoo.sales.orders.promised",
           lambda now: {"promised_from": (now - timedelta(days=60)).isoformat(), "promised_to": (now + timedelta(days=45)).isoformat(), "limit": 100}, _odoo_page, _odoo),
    Source("greenhouse", "Greenhouse", "people", "jobs", "greenhouse.jobs.list", lambda _: {}, lambda d, asked: _paged(d if isinstance(d, list) else None, asked), _greenhouse),
)
SUPPORTED = {s.vendor for s in SOURCES}


def _read(source: Source, invoke: Callable[[str, dict[str, Any]], Any], now: datetime, late: Callable[[], bool]) -> Reading:
    made = Reading(source.vendor, source.label, source.area, source.kind, None, read_at=now.isoformat(), newest_first=source.newest_first,
                   old_open_known=source.old_open_known)
    params, raw, whole, seen = source.params(now), [], False, set()
    if late():
        made.reason = "There wasn't time to read it."
        return made
    try:
        said, plainer = 0, list(source.plain)
        for _ in range(MAX_PAGES):
            result = invoke(source.action, params)
            while not result.success and "INVALID_FIELD" in str(result.error_message) and plainer:
                if late():
                    made.reason = "There wasn't time to read it."
                    return made
                params = plainer.pop(0)(now)
                result = invoke(source.action, params)
            if not result.success:
                made.reason = SIGN_IN if "auth" in str(result.error_code or "").lower() else "It didn't answer."
                return made
            rows, following, whole = source.page(result.data, params)
            if rows is None:
                made.reason = UNREADABLE
                return made
            raw += rows
            counted = source.total(result.data)
            said = max(said, counted if isinstance(counted, int) else 0)  # The last page needn't repeat it.
            whole = whole and len(raw) >= said
            if not following or len(raw) >= MAX_ROWS or late():
                break
            params = {**params, **following}
    except Exception as exc:  # noqa: BLE001 — one app must not stop the others.
        logger.warning("business assessment read failed app=%s error=%s", source.vendor, type(exc).__name__)
        made.reason = "It didn't answer."
        return made
    made.rows, unclear = [], 0
    for item in raw:
        row = source.row(item) if isinstance(item, dict) else None
        if row is None:
            unclear += 1
        elif row and (source.kind == "ads" or not row["id"] or row["id"] not in seen):  # A list that moved while it was read repeats some.
            seen.add(row["id"])
            made.rows.append(row)
    if unclear and not made.rows:
        made.rows, made.reason = None, UNREADABLE
        return made
    made.complete = whole and not unclear
    made.reason = (f"Only {len(made.rows):,} records were read, and there may be more." if not whole
                   else f"{unclear:,} of its records couldn't be understood." if unclear else source.note)
    return made


def _workflows(client: Any, org_id: str, now: datetime, read_at: str) -> Reading:
    made = Reading("gravitre", "Gravitre workflows", "operations", "runs", None, read_at=read_at)
    try:
        got = (client.table("workflow_runs").select("id,status,created_at,workflow_id").eq("org_id", org_id).eq("environment", "production").eq("run_type", "execute")
               .gte("created_at", _since(now)).order("created_at", desc=True).limit(MAX_ROWS).execute().data or [])
        ids = sorted({str(r["workflow_id"]) for r in got if r.get("workflow_id")})[:200]
        names = {str(d["id"]): d.get("name") for d in (client.table("workflow_defs").select("id,name").eq("org_id", org_id).in_("id", ids).execute().data or [])} if ids else {}
    except Exception as exc:  # noqa: BLE001
        logger.warning("business assessment runs failed error=%s", type(exc).__name__)
        made.reason = "Its runs couldn't be read."
        return made
    states = {"completed": "done", "partial_success": "done", "failed": "failed"}
    made.rows = [{"id": str(r["id"]), "name": names.get(str(r.get("workflow_id"))) or "A workflow", "created": moment(r.get("created_at")),
                  "state": states.get(str(r.get("status")), "other"), "href": f"/runs/{r['id']}"} for r in got]
    made.complete, made.newest_first = len(got) < MAX_ROWS, True
    return made


def in_use(app: dict[str, Any]) -> bool:
    """An app somebody switched off isn't connected, and a Staging app has no part in how the business is doing."""
    return app.get("status") not in OFF and normalize_environment_name(app.get("environment")) == "production"


def apps_in_use(connections: list[dict[str, Any]]) -> set[str]:
    """Each account by its ID, and each app by name."""
    return {name for c in connections if in_use(c) for name in (str(c["id"]), f"app:{c['vendor']}")}


def _came_from(message: dict[str, Any]) -> str:
    """The account a message came from, or only its app: most are kept without saying which account."""
    return str(message.get("source_connector_id") or f"app:{message.get('source_system')}")


def _only_account(client: Any, org_id: str, now: datetime, connections: list[dict[str, Any]]) -> set[str]:
    """Apps with one account, in use, and no other since the messages began. Only theirs can a message be when it doesn't say which account."""
    gone = client.table("connectors").select("type,deleted_at").eq("org_id", org_id).gte("deleted_at", _since(now)).limit(MAX_ROWS).execute().data or []
    every = [str(c["vendor"]) for c in connections] + [str(c.get("type")) for c in gone if c.get("deleted_at")]
    return {f"app:{c['vendor']}" for c in connections if in_use(c) and every.count(str(c["vendor"])) == 1}


def _customers(client: Any, org_id: str, now: datetime, connections: list[dict[str, Any]], read_at: str) -> Reading | None:
    made = Reading("messages", "Customer messages", "customers", "moods", None, read_at=read_at, newest_first=True)
    try:
        only = _only_account(client, org_id, now, connections)
        rows = (client.table("entity_observations").select("dimension,score,correction,status,observed_at,source_system,source_record_id,source_connector_id,evidence_quote")
                .eq("org_id", org_id).neq("status", "retracted").gte("observed_at", _since(now)).order("observed_at", desc=True).limit(MAX_ROWS).execute().data or [])
    except Exception as exc:  # noqa: BLE001
        logger.warning("business assessment messages failed error=%s", type(exc).__name__)
        made.reason = "They couldn't be read."
        return made
    using, cut = apps_in_use(connections), len(rows) >= MAX_ROWS
    kept = [r for r in rows if _came_from(r) in using]  # Not from an app removed, paused or moved to Staging since.
    made.rows = [r for r in kept if r.get("source_connector_id") or _came_from(r) in only]
    unsure = len(kept) - len(made.rows)
    made.complete = not cut and not unsure
    made.reason = " ".join(t for t in (f"Only the newest {MAX_ROWS:,} were read." if cut else "",
                                       f"{unsure:,} don't say which of the app's accounts they came from, so they aren't counted." if unsure else "") if t) or None
    made.connector = sorted({_came_from(r) for r in made.rows})
    return made if kept else None  # No messages were ever kept: there's nothing to report on.


def read_business(client: Any, org_id: str, connected: list[dict[str, Any]], settings: Any, *, now: datetime | None = None,
                  on_read: Callable[[int, list[dict[str, str]]], None] | None = None, started: float | None = None) -> tuple[list[Reading], list[str]]:
    """Every connected app this can read, and the names of the connected ones it can't.

    ``connected`` is what the workspace has now, so a revoked or removed app is never read.
    """
    from app.services.sealed_read_execution import invoke_compiled_read
    from app.services.tool_types import ToolContext

    now, began = now or datetime.now(timezone.utc), monotonic()

    def at() -> str:
        return (now + timedelta(seconds=max(0, monotonic() - began))).isoformat(timespec="seconds")

    connections = connected
    connected = [c for c in connected if in_use(c)]
    by_vendor: dict[str, list[dict[str, Any]]] = {}
    for c in sorted((c for c in connected if c["vendor"] in SUPPORTED), key=lambda c: not c.get("executable")):
        by_vendor.setdefault(c["vendor"], []).append(c)
    planned = [(s, n, app) for s in SOURCES for n, app in enumerate(by_vendor.get(s.vendor, []))]
    total, started, done, readings = min(MAX_APPS, sum(bool(app.get("executable")) for _, _, app in planned)), monotonic() if started is None else started, 0, []
    asked = [{"app": s.vendor, "label": f"{s.label} ({a.get('label') or n + 1})" if n else s.label} for s, n, a in planned if a.get("executable")][:total]
    for source, n, app in planned:
        if not app.get("executable") or done >= MAX_APPS:
            got = Reading(source.vendor, source.label, source.area, source.kind, None,
                          reason=f"Only {MAX_APPS} apps are read at a time." if app.get("executable") else SIGN_IN)
        else:
            if on_read:
                on_read(done, asked)
            done += 1
            ctx = ToolContext(settings=settings, client=client, org_id=org_id, actor_id=ACTOR, environment_name="production", connector_id=str(app["id"]))

            def invoke(action: str, params: dict[str, Any], ctx: Any = ctx) -> Any:
                # The check before a read must look at this account, not at another one of the same app.
                this = get_connector(client, org_id, ctx.connector_id, environment_name="production")
                return invoke_compiled_read(ctx, action, {**params, "connector_id": ctx.connector_id}, task_state={"_connector_row": this} if this else None)

            got = _read(source, invoke, now, lambda: monotonic() - started > MAX_SECONDS)
        got.connector, got.read_at = str(app["id"]), at() if app.get("executable") and got.rows is not None else None
        if n:  # Two accounts of one app stay apart.
            got.app, got.label = f"{got.app}-{n + 1}", f"{got.label} ({app.get('label') or n + 1})"
        readings.append(got)
    readings.append(_workflows(client, org_id, now, at()))
    customers = _customers(client, org_id, now, connections, at())
    if customers:
        readings.append(customers)
    return readings, sorted({str(c.get("label") or c["vendor"]) for c in connected if c["vendor"] not in SUPPORTED})
