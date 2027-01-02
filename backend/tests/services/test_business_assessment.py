"""Analyze my business: labelled synthetic companies, and what the briefing must and must not say about each."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.connectors.salesforce import SalesforceAPIError

from app.services import business_assessment_reads as reads
from app.services import tool_service
from app.services.business_assessment import Reading, _day, assess, money, without_removed_apps
from app.services.tool_types import NormalizedResult, ToolError

NOW = datetime(2027, 1, 1, 12, tzinfo=timezone.utc)
ORG = "00000000-0000-4000-8000-00000000c0de"


def ago(days: float) -> str:
    return (NOW - timedelta(days=days)).isoformat()


def deal(n, amount, state="open", close=-10, currency="USD"):
    return {"id": str(n), "properties": {"dealname": f"Deal {n}", "amount": amount and str(amount), "deal_currency_code": currency, "closedate": ago(close),
                                         "hs_is_closed": str(state != "open").lower(), "hs_is_closed_won": str(state == "won").lower()}}


def invoice(n, balance, due, sent=20, total=None, customer="Acme Inc"):
    return {"Id": str(n), "DocNumber": str(n), "Balance": balance, "TotalAmt": total or balance or 100, "TxnDate": ago(sent)[:10], "DueDate": ago(due)[:10],
            "CustomerRef": {"name": customer}, "CurrencyRef": {"value": "USD"}}


def ticket(n, created, status="solved", subject=None):
    return {"id": n, "subject": subject or f"Question {chr(65 + n % 26)}{chr(65 + n % 7)}", "created_at": ago(created), "status": status}


def ad(name, day, cost, clicks, conversions, currency="USD"):
    return {"customer": {"currencyCode": currency}, "campaign": {"id": name, "name": name}, "segments": {"date": ago(day)[:10]}, "metrics": {"costMicros": str(cost * 1_000_000), "clicks": str(clicks), "conversions": conversions}}


def incident(n, created, service="Checkout", status="resolved"):
    return {"id": f"P{n}", "title": f"Incident {n}", "created_at": ago(created), "resolved_at": ago(created - 0.1), "status": status, "service": {"summary": service}}


class Db:
    """The workspace's own tables. Every filter is applied, so a wrong workspace or environment shows."""

    def __init__(self, **tables):
        self.tables, self.down = tables, set()

    def table(self, name):
        return Query(self, name)


class Query:
    def __init__(self, db, name):
        self.db, self.name, self.rows = db, name, list(db.tables.get(name, []))

    def select(self, *_a, **_k): return self
    def order(self, *_a, **_k): return self

    def limit(self, n):
        self.rows = self.rows[:n]
        return self

    def eq(self, key, value):
        self.rows = [r for r in self.rows if r.get(key) == value]
        return self

    def neq(self, key, value):
        self.rows = [r for r in self.rows if r.get(key) != value]
        return self

    def in_(self, key, values):
        self.rows = [r for r in self.rows if r.get(key) in values]
        return self

    def gte(self, key, value):
        self.rows = [r for r in self.rows if str(r.get(key)) >= value]
        return self

    def execute(self):
        if self.name in self.db.down:
            raise ConnectionError("down")
        return SimpleNamespace(data=self.rows)


class Provider:
    """The apps themselves. Everything between them and the briefing is Gravitre's own code: each answer goes through the real tool function.

    ``apps`` is each app's own answer, a function of what was asked, or how it fails.
    """

    plans = staticmethod(lambda _asked: {"data": [], "has_more": False})  # Stripe's subscriptions, which ``test_renewals`` fills.

    def __init__(self, monkeypatch, apps):
        from app.connectors import google_ads, greenhouse, hubspot, jira, pagerduty, pipedrive_api, quickbooks, salesforce, stripe_api, zendesk
        from app.services import greenhouse_tools, intelligence_pack_tools, managed_service_desk_tools as desk, pipedrive_tools, tool_service as tools

        self.apps, self.asked = apps, []

        def put(where, name, value):
            monkeypatch.setattr(where, name, value)

        put(hubspot, "search_crm_objects_page", lambda *_a, **k: self.answer("hubspot", k))
        put(salesforce, "_request", lambda *_a, params, **_k: self.answer("salesforce", params))
        put(pipedrive_api, "_request", lambda *_a, params, **_k: self.answer("pipedrive", params))
        put(stripe_api.stripe.Invoice, "list", lambda **k: self.answer("stripe", k))
        put(stripe_api.stripe.Subscription, "list", lambda **k: self.plans(k))
        put(quickbooks, "_query", lambda _b, _t, sql: self.answer("quickbooks", {"sql": sql}))
        put(zendesk, "_request", lambda *_a, params, **_k: self.answer("zendesk", params))
        put(desk, "_request", lambda ctx, *_a, query, **_k: (ctx.connector_id, self.answer("freshservice", query)))
        put(pagerduty, "api_request", lambda *_a, params: self.answer("pagerduty", dict(params)))
        put(jira, "_request", lambda *_a, json_body: self.answer("jira", json_body))
        put(google_ads, "_search", lambda _t, _c, query, **_k: self.answer("google_ads", {"query": query}))
        put(greenhouse, "_request", lambda *_a, params: self.answer("greenhouse", params or {}))
        for name, signed_in in {"_hubspot_connector_and_token": ("c", "t"), "_salesforce_connector_and_session": ("c", "t", "https://x"), "_stripe_connector_and_key": ("c", "k", None),
                                "_quickbooks_connector_and_session": ("c", "t", "https://x"), "_zendesk_credentials": ("c", "acme", None, None, "t"), "_pagerduty_connector_read": ("c", "t"),
                                "_jira_connector_and_session": ("c", "t", "cloud"), "_google_vendor_token": ("c", "t"), "_connector_by_type": {}, "_ads_customer_id": "1234567890",
                                "_ads_developer_token": "d", "_ads_login_customer_id": None}.items():
            put(tools, name, lambda *_a, signed_in=signed_in, **_k: signed_in)
        put(pipedrive_tools, "_session", lambda *_a: ("c", "t", "https://x"))
        put(greenhouse_tools, "_session", lambda *_a: ("c", "k"))
        put(intelligence_pack_tools, "emit_pack_source_notification", lambda *_a, **_k: None)

    def answer(self, app, asked):
        self.asked.append((app, asked))
        answer = self.apps[app]
        if isinstance(answer, (str, Exception)):
            raise ToolError("no", code=answer) if isinstance(answer, str) else answer
        return answer(asked) if callable(answer) else answer


def company(monkeypatch, apps: dict, *, db=None, connected=None):
    """Returns the briefing and the calls made."""
    calls, provider = [], Provider(monkeypatch, apps)

    def invoke(ctx, action, params, *, task_state=None):
        calls.append((ctx.org_id, ctx.environment_name, ctx.connector_id, action, params, task_state))
        try:
            return tool_service._TOOL_REGISTRY[action](ctx, params)
        except ToolError as exc:  # As invoke_tool answers.
            return NormalizedResult(success=False, action=action, error_code=exc.code, error_message=str(exc))

    monkeypatch.setattr("app.services.sealed_read_execution.invoke_compiled_read", invoke)
    monkeypatch.setattr(reads, "get_connector", lambda _c, org, connector, **_k: {"id": connector, "org_id": org})
    connected = connected if connected is not None else [{"id": f"c-{a}", "vendor": a, "label": a, "executable": True} for a in apps]
    readings, missing = reads.read_business(db or Db(), ORG, connected, SimpleNamespace(), now=NOW)
    company.asked = provider.asked
    return assess(readings, now=NOW, not_supported=missing), calls


def hubspot(*deals, more=False): return {"results": list(deals), "total": len(deals) + 5000 * more, **({"paging": {"next": {"after": "9"}}} if more else {})}
def quickbooks(*invoices): return {"QueryResponse": {"Invoice": list(invoices), "startPosition": 1, "maxResults": len(invoices)}, "time": "now"}
def salesforce(*deals): return {"done": True, "totalSize": len(deals), "records": list(deals)}
def pipedrive(*deals): return {"success": True, "data": list(deals) or None, "additional_data": {"pagination": {"start": 0, "limit": 100, "more_items_in_collection": False}}}


def sf(n, amount, currency="USD", **more):
    return {"Id": f"006{n}", "Name": f"Deal {n}", "Amount": amount, "CloseDate": "2027-02-01", "IsClosed": False, "IsWon": False, **({"CurrencyIsoCode": currency} if currency else {}), **more}


def issue(n, created, done=None):
    return {"key": f"ENG-{n}", "fields": {"summary": f"Task {n}", "created": ago(created), "resolutiondate": None if done is None else ago(done)}}


def found(brief): return {f["id"]: f for f in brief["findings"]}
def figure(brief, key): return next(m for m in brief["metrics"] if m["id"] == key)
def area(brief, key): return next(a for a in brief["coverage"]["areas"] if a["area"] == key)


FINANCE = {"quickbooks": quickbooks(invoice(1, 9000, 75), invoice(2, 1000, 12), invoice(3, 2000, -5), invoice(4, 0, 30, total=500), invoice(5, 300, 0))}
MARKETING = {"google_ads": [ad("Brand", 5, 500, 900, 4), ad("Video", 6, 1500, 400, 0), ad("Brand", 40, 600, 500, 12), ad("Video", 41, 1400, 100, 8)]}
SUPPORT = {"zendesk": {"tickets": [*(ticket(n, 3 + n % 20, subject="Cannot log in" if n < 8 else None) for n in range(20)), *(ticket(50 + n, 35 + n) for n in range(10)),
                                   *(ticket(80 + n, 12 + n, "open") for n in range(4))]}}
ENGINEERING = {"pagerduty": {"incidents": [*(incident(n, n + 1) for n in range(4)), incident(9, 8, "Search")], "more": False},
               "jira": {"isLast": True, "issues": [issue(n, n + 1, 1 if n < 3 else None) for n in range(12)]}}
SALES = {"hubspot": hubspot(deal(1, 50_000, close=20), deal(2, 30_000, close=-20), deal(3, None), deal(4, 9_000, currency="EUR"),
                            *(deal(10 + n, 10_000, "won", 10) for n in range(2)), *(deal(20 + n, 10_000, "won", 45) for n in range(5)), *(deal(30 + n, 5_000, "lost", 12) for n in range(4)))}


def run(n, status, org=ORG, env="production", kind="execute"):
    return {"id": f"r{n}", "org_id": org, "environment": env, "run_type": kind, "status": status, "created_at": ago(3), "workflow_id": "w"}


NIGHTLY = [{"id": "w", "org_id": ORG, "name": "Nightly sync"}]
OPERATIONS = {"workflow_runs": [*(run(n, "failed") for n in range(4)), *(run(10 + n, "completed") for n in range(6))], "workflow_defs": NIGHTLY}


@pytest.mark.parametrize(("apps", "first", "expected", "not_said"), [
    (FINANCE, "quickbooks:overdue", {"quickbooks:overdue"}, {"sales", "marketing", "engineering"}),
    (MARKETING, "google_ads:clicks_not_conversions", {"google_ads:no_conversions", "google_ads:clicks_not_conversions"}, {"finance", "sales"}),
    (SUPPORT, "zendesk:new_tickets", {"zendesk:new_tickets", "zendesk:waiting_tickets", "zendesk:same_subject"}, {"finance", "marketing"}),
    (ENGINEERING, "pagerduty:repeat_incidents", {"pagerduty:repeat_incidents", "jira:backlog_grows"}, {"finance", "customers"}),
    (SALES, "hubspot:late_deals", {"hubspot:late_deals", "hubspot:won"}, {"finance", "customers"}),
    ({}, "gravitre:failed_runs", {"gravitre:failed_runs"}, {"sales", "finance", "marketing", "customers", "engineering", "people"}),
    ({**FINANCE, **MARKETING, **SUPPORT, **ENGINEERING, **SALES}, "quickbooks:overdue",
     {"quickbooks:overdue", "google_ads:no_conversions", "google_ads:clicks_not_conversions", "zendesk:new_tickets", "zendesk:waiting_tickets", "zendesk:same_subject",
      "pagerduty:repeat_incidents", "jira:backlog_grows", "hubspot:late_deals", "hubspot:won", "gravitre:failed_runs"}, {"people"}),
], ids=["finance", "marketing", "customer service", "engineering", "sales", "operations", "mixed"])
def test_each_company_gets_its_own_findings(monkeypatch, apps, first, expected, not_said):
    brief, calls = company(monkeypatch, apps, db=Db(**OPERATIONS) if "gravitre:failed_runs" in expected else None)
    assert set(found(brief)) == expected and brief["findings"][0]["id"] == first
    assert brief["summary"][0].startswith(found(brief)[first]["title"])
    assert {a for a in not_said if area(brief, a)["state"] != "not_connected"} == set()
    assert {(c[0], c[1]) for c in calls} <= {(ORG, "production")} and all(c[3].endswith((".list", ".search", ".query", ".performance")) for c in calls)
    for f in brief["findings"]:
        assert f["metrics"] and all(any(m["id"] == x for m in brief["metrics"]) for x in f["metrics"])
        assert f["basis"] == "observed" and 1 <= len(f["records"]) <= 5 and f["record_count"] >= len(f["records"])


def test_the_figures_are_the_records_figures(monkeypatch):
    brief, _ = company(monkeypatch, {**FINANCE, **SALES})
    assert (figure(brief, "quickbooks:unpaid")["value"], figure(brief, "quickbooks:overdue")["value"]) == (12_300, 10_000)  # Due today isn't late.
    assert [r["id"] for r in found(brief)["quickbooks:overdue"]["records"]] == ["1", "2"]
    pipeline = figure(brief, "hubspot:open_pipeline")
    assert (pipeline["value"], pipeline["currency"]) == (80_000, "USD") and "1 without an amount; 1 in other currencies" in pipeline["meaning"]
    won = figure(brief, "hubspot:won")
    assert (won["value"], won["before"], won["change"], won["better"]) == (20_000, 50_000, -0.6, False)
    assert figure(brief, "hubspot:win_rate")["value"] == 0.333
    assert all(m["source"] and m["period"] and m["meaning"] and m["as_of"] for m in brief["metrics"])


def test_every_other_departments_figures_are_the_records_own(monkeypatch):
    """Worked out by hand from the labelled records, not taken from the code."""
    brief, _ = company(monkeypatch, {**MARKETING, **SUPPORT, **ENGINEERING})
    spend = figure(brief, "google_ads:ad_spend")
    assert (spend["value"], spend["before"], spend["currency"]) == (2_000, 2_000, "USD")  # 500 and 1,500; before, 600 and 1,400.
    for key, now, before in (("google_ads:clicks", 1_300, 600), ("google_ads:conversions", 4, 20), ("zendesk:new_tickets", 24, 10), ("zendesk:waiting_tickets", 4, None),
                             ("pagerduty:incidents", 5, 0), ("pagerduty:time_to_resolve", 2.4, None), ("jira:issues_opened", 12, 0), ("jira:issues_closed", 3, 0)):
        assert (figure(brief, key)["value"], figure(brief, key)["before"]) == (now, before), key
    assert found(brief)["google_ads:no_conversions"]["detail"] == "$1,500 of $2,000 in the last 30 days."
    assert [r["name"] for r in found(brief)["google_ads:clicks_not_conversions"]["records"]] == ["Brand: 12 to 4 conversions", "Video: 8 to 0 conversions"]
    assert found(brief)["zendesk:same_subject"]["title"].startswith("8 ")
    brief, _ = company(monkeypatch, {"google_ads": [ad("A", 5, 90, 10, 0, "EUR")]})
    assert "€90 of €90" in found(brief)["google_ads:no_conversions"]["detail"]


def test_a_finding_links_every_figure_it_speaks_of(monkeypatch):
    brief, _ = company(monkeypatch, {**FINANCE, **SALES, "salesforce": salesforce(sf(1, 20_000, Account={"Name": "Acme"}))})
    assert found(brief)["salesforce:owes_and_buys"]["metrics"] == ["salesforce:open_pipeline", "quickbooks:overdue"]
    apart = found(brief)["hubspot:open_pipeline_differs"]
    assert [r["name"] for r in apart["records"]] == ["HubSpot: Deal 1", "Salesforce: Deal 1", "HubSpot: Deal 2"] and apart["record_count"] == 3


@pytest.mark.parametrize("now", [0, 6])
def test_a_change_shows_its_records_even_when_nothing_is_left_this_month(monkeypatch, now):
    apps = {"quickbooks": quickbooks(*(invoice(n, 0, 0, sent=10, total=100) for n in range(now)), *(invoice(20 + n, 0, 0, sent=45, total=1000) for n in range(6))),
            "hubspot": hubspot(*(deal(n, 10, "won", 5) for n in range(now)), *(deal(20 + n, 1000, "won", 45) for n in range(6))),
            "pagerduty": {"more": False, "incidents": [incident(n, 40 + n, f"Service {n}") for n in range(6)]}}
    brief, _ = company(monkeypatch, apps)
    for key, one in (("quickbooks:billed", "Invoice "), ("hubspot:won", "Deal "), ("pagerduty:incidents", "Incident ")):
        f = found(brief)[key]
        assert f["record_count"] == 6 and f["records"][0]["name"].startswith(one if now and key != "pagerduty:incidents" else f"In the days before: {one}"), key


def test_a_goal_about_one_workflow_counts_that_workflow(monkeypatch):
    runs = [*({**run(n, "failed"), "workflow_id": f"w{min(n // 4, 2)}"} for n in range(10)), *(run(20 + n, "completed") for n in range(5))]
    brief, _ = company(monkeypatch, {}, db=Db(workflow_runs=runs, workflow_defs=[{"id": f"w{n}", "org_id": ORG, "name": f"Flow {n}"} for n in range(3)]))
    goal = brief["recommendations"][0]["goal"]
    assert (found(brief)["gravitre:failed_runs"]["record_count"], goal["metric"], goal["baseline"]) == (10, "Flow 0 failed runs in 30 days", 4)


def test_a_list_shorter_than_the_app_says_is_not_whole(monkeypatch):
    def half(q):
        rows = [deal(n, 10) for n in (range(100, 150) if q.get("after") else range(100))]
        return {"results": rows, "total": 300, **({} if q.get("after") else {"paging": {"next": {"after": "100"}}})}

    brief, calls = company(monkeypatch, {"hubspot": half})
    assert len(calls) == 2 and area(brief, "sales")["apps"][0]["records"] == 150
    assert brief["complete"] is False and figure(brief, "hubspot:open_pipeline")["confidence"] == "partial"


def test_a_list_that_ends_exactly_on_a_page_is_whole(monkeypatch):
    """HubSpot can offer a next page that turns out to hold nothing."""
    def exactly(said):
        return lambda q: {"results": [] if q.get("after") else [deal(n, 10) for n in range(100)], "total": said, **({} if q.get("after") else {"paging": {"next": {"after": "100"}}})}

    def forgets(q):  # The last page needn't say the total again.
        page = exactly(140)(q)
        return {k: v for k, v in page.items() if k != "total"} if q.get("after") else page

    for answers, state in ((exactly(100), "checked"), (exactly(140), "partly"), (forgets, "partly")):
        brief, calls = company(monkeypatch, {"hubspot": answers})
        app = area(brief, "sales")["apps"][0]
        assert (len(calls), app["records"], app["state"]) == (2, 100, state)


def test_what_is_drawn_is_what_the_figures_say(monkeypatch):
    """A chart is part of a whole or a comparison; every number in it is a figure, a count or an amount the finding already gives."""
    brief, _ = company(monkeypatch, {**FINANCE, **MARKETING, **SUPPORT, **ENGINEERING, **SALES})
    drawn = [f for f in brief["findings"] if f["chart"]]
    assert {f["chart"]["kind"] for f in drawn} == {"share", "compare"}
    for f in drawn:
        known = {v for m in f["metrics"] for v in (figure(brief, m)["value"], figure(brief, m)["before"])} | {f["record_count"]}
        chart = f["chart"]
        if chart["kind"] == "share":
            assert 0 < chart["part"] <= chart["whole"] and (chart["part"] in known or money(chart["part"], chart["currency"]) in f["title"] + f["detail"]), f["id"]
        else:
            assert {row["value"] for row in chart["rows"]} <= known, f["id"]
    late = found(brief)["hubspot:late_deals"]
    assert late["records_label"] == f"{late['record_count']} deal{'s' * (late['record_count'] != 1)}" and late["records_order"] == "Largest first"
    assert [r["value"] for r in late["records"]] == sorted((r["value"] for r in late["records"]), key=lambda v: -float(v.replace("$", "").replace(",", "")))
    assert all(f["short"] and len(f["short"]) < 60 for f in brief["findings"])


def test_an_app_says_what_was_read_and_whether_signing_in_would_help(monkeypatch):
    brief, _ = company(monkeypatch, {"hubspot": hubspot(deal(1, 10)), "quickbooks": ToolError("signed out", code="AUTH_EXPIRED"), "zendesk": ToolError("busy", code="UPSTREAM")})
    apps = {a["app"]: a for x in brief["coverage"]["areas"] for a in x["apps"]}
    assert (apps["hubspot"]["counted"], apps["hubspot"]["sign_in"]) == ("1 deal", False)
    assert (apps["quickbooks"]["counted"], apps["quickbooks"]["sign_in"]) == (None, True) and apps["zendesk"]["sign_in"] is False


@pytest.mark.parametrize("amount,currency,said", [(1234.4, "USD", "$1,234"), (-5, "USD", "-$5"), (90, "EUR", "€90"), (90, "GBP", "£90"), (90, "CHF", "90 CHF"), (90, "", "90"), (90, None, "90"), (0.4, "USD", "$0.40"), (0, "USD", "$0")])
def test_an_amount_keeps_the_currency_it_was_given(amount, currency, said):
    assert money(amount, currency) == said


def test_a_date_has_its_year_only_when_it_could_be_mistaken():
    assert [_day(NOW - timedelta(days=d), NOW) for d in (24, 400)] == ["December 8", "November 27, 2025"]


def test_a_goal_starts_from_the_records_and_aims_at_what_they_reached_before(monkeypatch):
    brief, _ = company(monkeypatch, {**FINANCE, **MARKETING, **SUPPORT, **ENGINEERING, **SALES})
    goals = {r["id"]: r["goal"] for r in brief["recommendations"]}
    assert all(goals.values()) and (goals["google_ads:clicks_not_conversions"]["baseline"], goals["google_ads:clicks_not_conversions"]["target"]) == (4, 20)
    assert {k: (goals[k]["baseline"], goals[k]["target"]) for k in ("hubspot:won", "zendesk:new_tickets", "jira:backlog_grows")} == {
        "hubspot:won": (20_000, 50_000), "zendesk:new_tickets": (24, 10), "jira:backlog_grows": (3, 12)}
    assert goals["hubspot:won"]["text"] == "Bring the amount won in HubSpot back to $50,000" and goals["hubspot:won"]["metric"] == "Amount won in 30 days"
    assert goals["zendesk:new_tickets"]["text"] == "Bring new tickets in Zendesk back to 10"
    assert all(g["metric"] and g["days"] == 30 for g in goals.values() if g)


def test_what_cannot_be_added_up_is_still_counted(monkeypatch):
    abroad = {**invoice(8, 700, 30), "CurrencyRef": {"value": "EUR"}}
    brief, _ = company(monkeypatch, {"quickbooks": quickbooks(*(invoice(n, 100, -5) for n in range(3)), abroad), "hubspot": hubspot(deal(1, 50_000, close=20), deal(2, None, close=9))})
    assert found(brief)["quickbooks:overdue"]["title"] == "€700 is overdue" and figure(brief, "quickbooks:unpaid")["value"] == 300
    assert found(brief)["hubspot:late_deals"]["title"] == "2 open deals are past their close date"
    assert "1 without an amount or in another currency is counted but not added up" in found(brief)["hubspot:late_deals"]["detail"]


def test_recommendations_can_become_goals_and_doing_nothing_is_a_choice(monkeypatch):
    brief, _ = company(monkeypatch, FINANCE)
    first = brief["recommendations"][0]
    assert first["goal"] == {"text": "Collect the $10,000 overdue in QuickBooks", "metric": "Overdue invoices", "baseline": 10_000, "target": 0, "unit": "USD", "days": 30, "needs": ["QuickBooks"]}
    assert first["why_this_place"] and first["why_it_matters"] and first["advisory_only"] and brief["no_action"]


def test_a_new_workspace_gets_no_findings_and_no_all_clear(monkeypatch):
    brief, calls = company(monkeypatch, {}, db=Db(workflow_runs=[]))
    assert calls == [] and brief["findings"] == brief["recommendations"] == brief["metrics"] == []
    assert "Nothing stood out" in brief["summary"][0] and "only what was read" in brief["summary"][0]
    assert "Nothing is connected for Sales, Finance" in brief["summary"][-1]


@pytest.mark.parametrize("failure", [TimeoutError("slow"), "AUTH_EXPIRED", "RATE_LIMITED"])
def test_an_app_that_fails_is_named_and_the_rest_still_count(monkeypatch, failure):
    brief, _ = company(monkeypatch, {**FINANCE, "zendesk": failure})
    assert brief["complete"] is False and area(brief, "customers")["state"] == "couldnt_check"
    assert "Couldn't read Zendesk, so this is incomplete." in brief["summary"] and "quickbooks:overdue" in found(brief)
    assert not any(m["app"] == "zendesk" for m in brief["metrics"])
    assert ("signed in again" in area(brief, "customers")["apps"][0]["reason"]) == (failure == "AUTH_EXPIRED")


def test_a_revoked_app_is_not_read_and_an_unsupported_one_is_named(monkeypatch):
    brief, calls = company(monkeypatch, FINANCE, connected=[
        {"id": "a", "vendor": "quickbooks", "label": "QuickBooks", "executable": False}, {"id": "b", "vendor": "canva", "label": "Canva", "executable": True}])
    assert calls == [] and area(brief, "finance")["state"] == "couldnt_check"
    assert brief["coverage"]["connected_but_not_read"] == ["Canva"] and brief["complete"] is False


def test_an_app_switched_off_or_in_staging_is_not_part_of_it(monkeypatch):
    books = {"vendor": "quickbooks", "label": "Books", "executable": True}
    brief, calls = company(monkeypatch, FINANCE, connected=[{**books, "id": "a", "status": "active", "environment": "staging"}, {**books, "id": "b", "status": "inactive", "executable": False}])
    assert calls == [] and area(brief, "finance")["state"] == "not_connected" and brief["complete"] is True


def test_two_apps_that_disagree_are_shown_apart(monkeypatch):
    brief, _ = company(monkeypatch, {**SALES, "salesforce": salesforce(sf(1, 20_000))})
    assert found(brief)["hubspot:open_pipeline_differs"]["kind"] == "conflict"
    assert [m["value"] for m in brief["metrics"] if m["key"] == "open_pipeline"] == [80_000, 20_000]
    assert not any(m["value"] == 100_000 for m in brief["metrics"])


def no_such_field(asked):
    """A Salesforce account with one currency doesn't have the currency field."""
    if "CurrencyIsoCode" in asked["q"]:
        raise SalesforceAPIError("Salesforce API 400: /query", status_code=400, details=[{"errorCode": "INVALID_FIELD", "message": "No such column 'CurrencyIsoCode'"}])
    return salesforce(sf(1, 20_000, None))


def test_salesforce_currencies_are_never_added_together(monkeypatch):
    brief, _ = company(monkeypatch, {"salesforce": salesforce(sf(1, 20_000), sf(2, 1_000), sf(3, 90_000, "JPY"))})
    pipeline = figure(brief, "salesforce:open_pipeline")
    assert (pipeline["value"], pipeline["currency"]) == (21_000, "USD") and "1 in other currencies" in pipeline["meaning"]
    assert "CurrencyIsoCode" in company.asked[0][1]["q"]
    brief, _ = company(monkeypatch, {**SALES, "salesforce": no_such_field})
    assert "Salesforce didn't name a currency" in found(brief)["hubspot:open_pipeline_differs"]["detail"] and brief["complete"]
    refused = SalesforceAPIError("Salesforce API 400: /query", status_code=400, details=[{"errorCode": "MALFORMED_QUERY"}])
    brief, _ = company(monkeypatch, {"salesforce": refused})  # Any other refusal isn't asked again without the currency.
    assert area(brief, "sales")["state"] == "couldnt_check" and len(company.asked) == 1


@pytest.mark.parametrize("change", [{"CurrencyRef": {"value": "EUR"}}, None], ids=["invoices", "deals"])
def test_amounts_in_two_currencies_make_no_trend(monkeypatch, change):
    if change:
        sent = [invoice(n, 0, 0, sent=10, total=100) for n in range(3)] + [{**invoice(10 + n, 0, 0, sent=10, total=900), **change} for n in range(3)] + [invoice(20 + n, 0, 0, sent=45, total=200) for n in range(4)]
        brief, _ = company(monkeypatch, {"quickbooks": quickbooks(*sent)})
        m = figure(brief, "quickbooks:billed")
    else:
        brief, _ = company(monkeypatch, {"hubspot": hubspot(*(deal(n, 100, "won", 5, "EUR") for n in range(3)), *(deal(10 + n, 100, "won", 5) for n in range(3)), *(deal(20 + n, 100, "won", 45) for n in range(6)))})
        m = figure(brief, "hubspot:won")
    assert (m["value"], m["before"], m["better"]) == (300, None, None) and "Left out: 3" in m["meaning"] and brief["findings"] == []


def test_one_customer_seen_in_two_departments(monkeypatch):
    deals = pipedrive({"id": 7, "title": "Renewal", "value": 4000, "currency": "USD", "status": "open", "org_name": "ACME, Inc.", "expected_close_date": "2027-02-01"})
    brief, _ = company(monkeypatch, {**FINANCE, "pipedrive": deals})
    both = found(brief)["pipedrive:owes_and_buys"]
    assert both["areas"] == ["sales", "finance"] and both["sources"] == ["Pipedrive", "QuickBooks"] and "Matched by company name" in both["detail"]


def test_unhappier_customers_behind_a_steady_ticket_count(monkeypatch):
    said = [{"org_id": ORG, "dimension": "sentiment", "score": 0.6 if n < 6 else -0.7, "status": "active", "observed_at": ago(28 - 2 * n), "source_system": "zendesk",
             "source_record_id": f"m{n}", "evidence_quote": f"Message {n}"} for n in range(12)]
    steady = {"zendesk": {"tickets": [*(ticket(n, n + 1) for n in range(20)), *(ticket(40 + n, 31 + n) for n in range(20))]}}
    brief, _ = company(monkeypatch, steady, db=Db(entity_observations=said))
    assert found(brief)["messages:sentiment"]["kind"] == "risk" and found(brief)["zendesk:quiet_unhappiness"]["kind"] == "conflict"
    assert "not proof" in found(brief)["messages:sentiment"]["why"]


def test_small_changes_and_small_numbers_are_not_trends(monkeypatch):
    for now, before, said in ((2, 1, False), (4, 2, False), (2, 4, False), (5, 2, True), (2, 5, True)):  # Five in one of the two periods is the least.
        brief, _ = company(monkeypatch, {"zendesk": {"tickets": [*(ticket(n, n + 1) for n in range(now)), *(ticket(20 + n, 40 + n) for n in range(before))]}})
        assert (figure(brief, "zendesk:new_tickets")["direction"] is not None) == said == bool(brief["findings"])


def test_a_list_that_stopped_early_makes_no_trend(monkeypatch):
    brief, _ = company(monkeypatch, {"hubspot": hubspot(deal(1, 50_000, close=20), *(deal(n, 10, "won", 3) for n in range(2, 9)), *(deal(100 + n, 1, close=-5) for n in range(992)), more=True)})
    assert brief["complete"] is False and area(brief, "sales")["state"] == "partly"
    assert not any(m["key"] == "won" for m in brief["metrics"]) and figure(brief, "hubspot:open_pipeline")["confidence"] == "partial"


def test_more_than_one_page_is_read_once_each(monkeypatch):
    many = [ticket(n, n / 8) for n in range(250)]
    brief, calls = company(monkeypatch, {"zendesk": lambda p: {"tickets": many[(p.get("page", 1) - 1) * 100:p.get("page", 1) * 100]}})
    assert [c[4].get("page", 1) for c in calls] == [1, 2, 3] and area(brief, "customers")["apps"][0]["records"] == 250
    assert company.asked[0][1]["sort_order"] == "desc"
    # A ticket opened while the list was read pushes the last one of each page onto the next.
    moving = lambda p: {"tickets": many[max(0, (p.get("page", 1) - 1) * 100 - (p.get("page", 1) - 1)):p.get("page", 1) * 100 - (p.get("page", 1) - 1)]}
    brief, _ = company(monkeypatch, {"zendesk": moving})
    assert area(brief, "customers")["apps"][0]["records"] == 250


def test_repeated_workflow_failures_are_this_workspaces_own(monkeypatch):
    runs = [*(run(n, "failed") for n in range(4)), *(run(10 + n, "completed") for n in range(6)), *(run(20 + n, "failed", org="other") for n in range(9)),
            *(run(40 + n, "failed", env="staging") for n in range(9)), *(run(60 + n, "failed", kind="dry_run") for n in range(9))]
    brief, _ = company(monkeypatch, {}, db=Db(workflow_runs=runs, workflow_defs=[{"id": "w", "org_id": ORG, "name": "Nightly sync"}]))
    assert found(brief)["gravitre:failed_runs"]["detail"] == "That's 4 of 10. “Nightly sync” failed 4 times."


def test_the_same_records_give_the_same_briefing(monkeypatch):
    apps = {**FINANCE, **SALES, **SUPPORT, **MARKETING, **ENGINEERING}
    assert company(monkeypatch, apps)[0] == company(monkeypatch, dict(reversed(apps.items())))[0]


def test_records_in_an_unknown_form_are_not_an_empty_app(monkeypatch):
    brief, _ = company(monkeypatch, {"hubspot": hubspot({"id": "1", "properties": {"dealname": "No state"}})})
    assert area(brief, "sales")["state"] == "couldnt_check" and brief["metrics"] == []


LISTS = {"hubspot": hubspot(), "salesforce": salesforce(), "pipedrive": pipedrive(), "stripe": {"data": [], "has_more": False}, "quickbooks": {"QueryResponse": {}, "time": "now"},
         "zendesk": {"tickets": []}, "freshservice": {"tickets": []}, "pagerduty": {"incidents": [], "more": False}, "jira": {"issues": [], "isLast": True}, "google_ads": [], "greenhouse": []}


@pytest.mark.parametrize("app", sorted(LISTS))
def test_an_app_with_nothing_in_it_is_not_one_that_answered_strangely(monkeypatch, app):
    def only(brief):
        return next(x for a in brief["coverage"]["areas"] for x in a["apps"] if x["app"] == app)

    empty = only(company(monkeypatch, {app: LISTS[app]})[0])
    assert (empty["records"], empty["state"]) == (0, "partly" if app == "freshservice" else "checked")
    strange = [{"odd": 1}] if app == "google_ads" else {"message": "moved"}  # Google leaves the list out when it's empty, so only its rows can be odd.
    assert only(company(monkeypatch, {app: strange})[0])["state"] == "couldnt_check"


@pytest.mark.parametrize(("app", "answer"), [*(("freshservice", a) for a in ({"tickets": {"data": [1]}}, {"tickets": None}, {}, {"meta": {}})),
                                             ("quickbooks", {"QueryResponse": {}, "Fault": {"type": "x"}}), ("quickbooks", {"QueryResponse": {"maxResults": 5}})])
def test_an_answer_without_its_list_is_not_zero(monkeypatch, app, answer):
    brief, _ = company(monkeypatch, {app: answer})
    assert not any(m["app"] == app for m in brief["metrics"]) and brief["complete"] is False


def test_google_ads_refusing_in_an_ordinary_answer_is_not_zero_spend(monkeypatch):
    from app.connectors import google_ads

    for answer, ok in (({"fieldMask": "x"}, True), ({"error": {"code": 3}}, False), ({"results": {}}, False)):
        client = SimpleNamespace(post=lambda *_a, answer=answer, **_k: SimpleNamespace(json=lambda: answer, status_code=200, text="x"))

        class Session:
            def __init__(self, **_k): pass
            def __enter__(self, client=client): return client
            def __exit__(self, *_a): return False

        monkeypatch.setattr(google_ads.httpx, "Client", Session)
        if ok:
            assert google_ads._search("t", "1234567890", "q", developer_token="d") == []
        else:
            with pytest.raises(google_ads.GoogleAdsAPIError):
                google_ads._search("t", "1234567890", "q", developer_token="d")
    answer = {"results": [{}] * 5, "nextPageToken": "more"}
    client.post = lambda *_a, **_k: SimpleNamespace(json=lambda: answer, status_code=200, text="x")
    monkeypatch.setattr(Session, "__enter__", lambda _s: client)
    with pytest.raises(google_ads.GoogleAdsAPIError, match="still had more"):  # Never a short list that looks whole.
        google_ads._search("t", "1234567890", "q", developer_token="d", page_size=1000)


def test_a_record_that_makes_no_sense_lowers_what_is_claimed_and_a_draft_does_not(monkeypatch):
    def bill(n, status="open", **more):
        return {"id": f"in_{n}", "status": status, "currency": "usd", "amount_remaining": 5000, "total": 5000, "created": int((NOW - timedelta(days=3)).timestamp()), **more}

    brief, _ = company(monkeypatch, {"stripe": {"has_more": False, "data": [bill(1), bill(2, "draft"), bill(3, "void")]}})
    assert brief["complete"] and figure(brief, "stripe:unpaid")["value"] == 50
    brief, _ = company(monkeypatch, {"stripe": {"has_more": False, "data": [bill(1), bill(2, currency=None), "?"]}})
    assert not brief["complete"] and area(brief, "finance")["apps"][0]["reason"] == "2 of its records couldn't be understood."
    assert figure(brief, "stripe:unpaid")["confidence"] == "partial"


def test_every_account_is_named_even_one_that_is_signed_out(monkeypatch):
    books = [{"id": "old", "vendor": "quickbooks", "label": "Old books", "executable": False}, {"id": "new", "vendor": "quickbooks", "label": "Books", "executable": True}]
    brief, calls = company(monkeypatch, FINANCE, connected=books)
    assert [(a["label"], a["state"]) for a in area(brief, "finance")["apps"]] == [("QuickBooks", "checked"), ("QuickBooks (Old books)", "couldnt_check")]
    assert any("Couldn't read QuickBooks (Old books)" in line for line in brief["summary"]) and {c[2] for c in calls} == {"new"}


def test_two_accounts_of_one_app_are_each_read_as_themselves_and_not_compared(monkeypatch):
    two = [{"id": i, "vendor": "hubspot", "label": i, "executable": True} for i in ("east", "west")]
    answers = iter((hubspot(deal(1, 100)), hubspot(deal(2, 900))))
    brief, calls = company(monkeypatch, {"hubspot": lambda _: next(answers)}, connected=two)
    assert [(c[4]["connector_id"], c[5]["_connector_row"]["id"]) for c in calls] == [("east", "east"), ("west", "west")]  # The check before the read looks at the same account.
    assert [m["value"] for m in brief["metrics"] if m["key"] == "open_pipeline"] == [100, 900] and brief["findings"] == []


def test_apps_beyond_the_limit_are_named_and_unsupported_ones_use_none_of_it(monkeypatch):
    many = [*({"id": f"x{n}", "vendor": "canva", "label": "Canva", "executable": True} for n in range(40)), *({"id": f"q{n}", "vendor": "quickbooks", "label": f"B{n}", "executable": True} for n in range(reads.MAX_APPS + 1))]
    brief, calls = company(monkeypatch, FINANCE, connected=many)
    states = [a["state"] for a in area(brief, "finance")["apps"]]
    assert len(calls) == reads.MAX_APPS and states.count("couldnt_check") == 1 and brief["complete"] is False


def test_a_long_analysis_stops_in_time_and_says_so(monkeypatch):
    clock = {"at": 0.0}
    monkeypatch.setattr(reads, "monotonic", lambda: clock["at"])

    def slow(_):
        clock["at"] += reads.MAX_SECONDS / 2.5
        return {**hubspot(*(deal(clock["at"] * 1000 + n, 10) for n in range(100)), more=True), "total": 900}

    brief, calls = company(monkeypatch, {"hubspot": slow, **FINANCE})
    assert [c[3] for c in calls] == ["hubspot.deals.search"] * 3  # Each page is asked for only while there is time.
    sales = area(brief, "sales")["apps"][0]
    assert (sales["records"], sales["state"], sales["read_at"]) == (300, "partly", (NOW + timedelta(seconds=reads.MAX_SECONDS * 1.2)).isoformat())
    assert area(brief, "finance")["apps"][0]["reason"] == "There wasn't time to read it." and "Only part of HubSpot was read." in brief["summary"]


def test_a_second_try_is_not_started_once_time_is_up(monkeypatch):
    """Salesforce is asked again without the currency when the account has only one. That is a new read too."""
    clock = {"at": 0.0}
    monkeypatch.setattr(reads, "monotonic", lambda: clock["at"])

    def slow(asked):
        clock["at"] += reads.MAX_SECONDS + 50
        return no_such_field(asked)

    brief, calls = company(monkeypatch, {"salesforce": slow})
    assert len(calls) == 1 and area(brief, "sales")["apps"][0]["reason"] == "There wasn't time to read it."


def test_a_finding_from_a_list_cut_short_still_has_its_figure(monkeypatch):
    """Everything read is from the last ten days, so new tickets can't be counted, only the ones that were read."""
    asked = []

    def busy(q):
        asked.append(q)
        return {"tickets": [ticket(len(asked) * 1000 + i, 1 + i % 9, subject="Cannot log in" if i % 2 else f"About {chr(97 + i % 26) * 3}") for i in range(100)]}

    brief, _ = company(monkeypatch, {"zendesk": busy})
    same = found(brief)["zendesk:same_subject"]
    assert same["title"] == "At least 500 new tickets are about the same thing" and same["metrics"] == ["zendesk:new_tickets_read"]
    assert (figure(brief, "zendesk:new_tickets_read")["value"], same["confidence"]) == (1000, "partial")
    assert all(f["metrics"] for f in brief["findings"])


@pytest.mark.parametrize("app", ["hubspot", "zendesk"])
def test_no_more_than_ten_pages_and_a_thousand_records_are_asked_for(monkeypatch, app):
    asked = []

    def endless(q):
        asked.append(q)
        n = len(asked) * 1000
        return {"tickets": [ticket(n + i, 1) for i in range(100)]} if app == "zendesk" else hubspot(*(deal(n + i, 5) for i in range(100)), more=True)

    brief, calls = company(monkeypatch, {app: endless})
    assert len(asked) == len(calls) == reads.MAX_PAGES == 10
    assert next(x for a in brief["coverage"]["areas"] for x in a["apps"] if x["app"] == app)["records"] == reads.MAX_ROWS == 1000 and brief["complete"] is False


def test_messages_cut_short_make_no_trend_and_say_so(monkeypatch):
    said = [{"org_id": ORG, "dimension": "sentiment", "score": 0.6 if n > 600 else -0.7, "status": "active", "observed_at": ago(n / 50), "source_system": "zendesk",
             "source_record_id": f"m{n}", "source_connector_id": "c-zendesk", "evidence_quote": f"Quote {n}"} for n in range(1400)]
    for kept, told in ((said, False), (said[::2], True)):
        brief, _ = company(monkeypatch, {"zendesk": {"tickets": []}}, db=Db(entity_observations=kept))
        messages = area(brief, "customers")["apps"][1]
        assert ("messages:sentiment" in found(brief), messages["reason"]) == (told, None if told else "Only the newest 1,000 were read.")
        assert ("Only part of Customer messages was read." in brief["summary"]) == (not told)


def test_finished_work_counts_whenever_it_was_opened(monkeypatch):
    """Twelve opened this month and twelve older ones finished isn't a growing pile."""
    both = [*(issue(n, n + 1) for n in range(12)), *(issue(50 + n, 200 + n, 3) for n in range(12))]
    brief, _ = company(monkeypatch, {"jira": {"issues": both, "isLast": True}})
    assert figure(brief, "jira:issues_closed")["value"] == 12 and "jira:backlog_grows" not in found(brief)
    assert "resolutiondate >=" in company.asked[0][1]["jql"]
    brief, _ = company(monkeypatch, {"jira": lambda q: {"issues": both[12:], "isLast": True} if q.get("nextPageToken") else {"issues": both[:12], "nextPageToken": "n"}})
    assert figure(brief, "jira:issues_closed")["value"] == 12 and brief["complete"]
    brief, _ = company(monkeypatch, {"jira": {"issues": [issue(n, n * 4 + 1) for n in range(12)], "isLast": False}})
    assert not any(m["key"] == "issues_closed" for m in brief["metrics"]) and brief["findings"] == []


def test_old_open_staff_tickets_are_not_claimed_to_be_counted(monkeypatch):
    tickets = [{"id": n, "subject": f"Laptop {chr(65 + n)}", "created_at": ago(n * 3 + 1), "status": 2} for n in range(8)]
    brief, _ = company(monkeypatch, {"freshservice": {"tickets": tickets}})
    opened = figure(brief, "freshservice:open_tickets")
    assert opened["confidence"] == "partial" and "Only those changed in the last 60 days count" in opened["meaning"]
    assert "Only those changed" in found(brief)["freshservice:waiting_tickets"]["detail"] and area(brief, "engineering")["state"] == "partly" and not brief["complete"]
    assert figure(brief, "freshservice:new_tickets")["confidence"] == "measured"


def test_more_than_a_hundred_are_read_from_each_app_that_gives_a_hundred_at_a_time(monkeypatch):
    def part(start): return range(start, min(start + 100, 250))

    apps = {"pipedrive": lambda q: {"success": True, "data": [{"id": n, "status": "open", "value": 1, "currency": "USD"} for n in part(q.get("start", 0))],
                                    "additional_data": {"pagination": {"more_items_in_collection": q.get("start", 0) < 200}}},
            "pagerduty": lambda q: {"incidents": [incident(n, n / 6) for n in part(int(q.get("offset", 0)))], "more": int(q.get("offset", 0)) < 200},
            "greenhouse": lambda q: [{"id": n, "name": "Role", "status": "closed"} for n in part((q.get("page", 1) - 1) * 100)],
            "stripe": lambda q: {"has_more": q.get("starting_after") != "in_199", "data": [
                {"id": f"in_{n}", "status": "paid", "currency": "usd", "amount_remaining": 0, "total": 100, "created": int(NOW.timestamp())} for n in part(int((q.get("starting_after") or "in_-1")[3:]) + 1)]}}
    brief, _ = company(monkeypatch, apps)
    assert {x["app"]: (x["records"], x["state"]) for a in brief["coverage"]["areas"] for x in a["apps"] if x["app"] != "gravitre" and x["label"] != "Stripe subscriptions"} == dict.fromkeys(apps, (250, "checked"))


@pytest.mark.parametrize(("source", "left", "shown"), [("c-hubspot", {"zendesk"}, False), ("c-hubspot", {"zendesk", "hubspot"}, True), (None, {"zendesk"}, False),
                                                       ("c-zendesk", {"zendesk"}, True), (None, {"zendesk", "hubspot"}, True)])
def test_a_removed_apps_messages_leave_with_it(monkeypatch, source, left, shown):
    said = [{"org_id": ORG, "dimension": "sentiment", "score": 0.6 if n < 6 else -0.7, "status": "active", "observed_at": ago(28 - 2 * n), "source_system": "hubspot",
             "source_record_id": f"m{n}", "source_connector_id": source, "evidence_quote": f"Quote {n}"} for n in range(12)]
    steady = {"zendesk": {"tickets": [*(ticket(n, n + 1) for n in range(20)), *(ticket(40 + n, 31 + n) for n in range(20))]}, "hubspot": hubspot(deal(1, 5, close=3))}
    brief, _ = company(monkeypatch, steady, db=Db(entity_observations=said))
    assert "Quote" in str(brief) and "zendesk:quiet_unhappiness" in found(brief)
    now = without_removed_apps(brief, {x for app in left for x in (f"c-{app}", f"app:{app}")})
    assert ("Quote" in str(now), "less happy" in str(now), "messages aren't shown" in str(now)) == (shown, shown, not shown)
    gone = [{**r, "source_connector_id": "c-removed"} for r in said]  # A new briefing doesn't read them either.
    assert "Quote" not in str(company(monkeypatch, steady, db=Db(entity_observations=gone))[0])


@pytest.mark.parametrize("state", [None, {"status": "paused"}, {"status": "active", "environment": "staging"}, {"status": "active"}])
def test_messages_that_name_no_account_count_only_while_their_app_is_in_use(monkeypatch, state):
    said = [{"org_id": ORG, "dimension": "sentiment", "score": 0.6 if n < 6 else -0.7, "status": "active", "observed_at": ago(28 - 2 * n), "source_system": "gmail",
             "source_record_id": f"m{n}", "source_connector_id": None, "evidence_quote": f"Quote {n}"} for n in range(12)]
    apps = [{"id": "z", "vendor": "zendesk", "label": "Zendesk", "executable": True}, *([{"id": "g", "vendor": "gmail", "label": "Gmail", "executable": True, **state}] if state else [])]
    brief, _ = company(monkeypatch, {"zendesk": {"tickets": []}}, db=Db(entity_observations=said), connected=apps)
    used = state == {"status": "active"}
    assert ("Quote" in str(brief)) == used
    if used:  # Gmail has no row of its own in the briefing, and is removed later.
        later = without_removed_apps(brief, reads.apps_in_use(apps[:1]))
        assert "Quote" not in str(later) and "messages aren't shown" in str(later)


@pytest.mark.parametrize("other", ["in use", "staging", "paused", "removed"])
@pytest.mark.parametrize("named", [True, False])
def test_with_two_accounts_a_message_counts_only_if_it_says_which(monkeypatch, other, named):
    said = [{"org_id": ORG, "dimension": "sentiment", "score": 0.6 if n < 6 else -0.7, "status": "active", "observed_at": ago(28 - 2 * n), "source_system": "hubspot",
             "source_record_id": f"m{n}", "source_connector_id": "east" if named else None, "evidence_quote": f"Quote {n}"} for n in range(12)]
    two = [{"id": i, "vendor": "hubspot", "label": i, "executable": True} for i in ("east", "west")]
    two[1] |= {"staging": {"environment": "staging"}, "paused": {"status": "paused"}}.get(other, {})
    gone = [{"org_id": ORG, "type": "hubspot", "deleted_at": ago(3)}] if other == "removed" else []
    brief, _ = company(monkeypatch, {"hubspot": hubspot(deal(1, 100))}, db=Db(entity_observations=said, connectors=gone), connected=two[:1] if gone else two)
    assert ("Quote" in str(brief), "12 don't say which of the app's accounts they came from" in str(brief)) == (named, not named)


def test_an_unnamed_message_leaves_with_its_app(monkeypatch):
    said = [{"org_id": ORG, "dimension": "sentiment", "score": 0.6 if n < 6 else -0.7, "status": "active", "observed_at": ago(28 - 2 * n), "source_system": "hubspot",
             "source_record_id": f"m{n}", "source_connector_id": None, "evidence_quote": f"Quote {n}"} for n in range(12)]
    brief, _ = company(monkeypatch, {"hubspot": hubspot(deal(1, 100))}, db=Db(entity_observations=said))
    assert "Quote" in str(brief) and "Quote" not in str(without_removed_apps(brief, {"another", "app:hubspot"}))  # Replaced by another account.


@pytest.mark.parametrize(("link", "kept"), [("https://acme.pagerduty.com/incidents/1", True), ("javascript:alert(1)", False), ("http://acme.example", False), ("//evil.example", False), ("/settings", False)])
def test_only_a_secure_page_is_linked(monkeypatch, link, kept):
    brief, _ = company(monkeypatch, {"pagerduty": {"more": False, "incidents": [{**incident(n, n + 1), "html_url": link} for n in range(4)]}})
    assert all(("href" in r) == kept for r in found(brief)["pagerduty:repeat_incidents"]["records"])


def test_an_app_removed_since_takes_its_records_out_of_the_briefing(monkeypatch):
    brief, _ = company(monkeypatch, {**FINANCE, **SUPPORT})
    assert without_removed_apps(brief, {"c-quickbooks", "c-zendesk"}) == brief
    left = without_removed_apps(brief, {"c-zendesk"})
    assert "Acme" not in str(left) and "QuickBooks" not in str({**left, "summary": left["summary"][:-1], "removed": []}) and "zendesk:new_tickets" in found(left)
    assert left["removed"] == left["summary"][-1:] == ["QuickBooks has been removed since, so its records aren't shown."] and area(left, "finance")["state"] == "not_connected"


def test_hiring_says_nothing_about_people(monkeypatch):
    role = {"id": 1, "name": "Engineer", "status": "open", "opened_at": ago(120), "notes": "Priya was let go", "hiring_team": {"recruiters": [{"name": "Dana Whitfield"}], "hiring_managers": [{"name": "Sam Okafor"}]}}
    brief, _ = company(monkeypatch, {"greenhouse": [role]})
    assert [f["id"] for f in brief["findings"]] == ["greenhouse:old_roles"] and brief["findings"][0]["records"][0]["name"] == "Engineer"
    assert not [name for name in ("Priya", "Dana", "Whitfield", "Sam", "Okafor") if name in str(brief)]
    assert {s.action for s in reads.SOURCES if s.area == "people"} == {"greenhouse.jobs.list"}


def test_the_briefing_is_for_owners_and_admins(monkeypatch):
    """It names customers, invoices and deals. A member still sees that an analysis ran."""
    from app.routers import intelligence_overview as overview

    rows = [{"id": "new", "org_id": ORG, "status": "running", "created_at": "2", "results": {"progress": {"reading": "HubSpot", "done": 1, "total": 3}}},
            {"id": "old", "org_id": ORG, "status": "partial", "created_at": "1", "results": {"insights": [1], "briefing": {"summary": ["Acme owes 9,000"]}}}]
    monkeypatch.setattr(overview, "_db", lambda _s: Db(intelligence_overview_sweeps=rows))
    for name in ("load_connected_connectors", "load_usage_by_connector", "load_installed_packs"):
        monkeypatch.setattr(overview, name, lambda *_a, **_k: {} if "usage" in name else [])
    monkeypatch.setattr(overview, "without_removed_apps", lambda found, _connected: found)
    for role, sees in (("owner", True), ("admin", True), ("member", False), ("support_lead", False)):
        who = ({"sub": "u"}, ORG, role)
        page, one = overview.overview(ORG, who, SimpleNamespace()), overview.sweep_status("old", ORG, who, SimpleNamespace())
        assert ("Acme" in str(page), "Acme" in str(one)) == (sees, False)
        assert page["latest_sweep"]["results"]["progress"]["reading"] == "HubSpot"
    assert page["briefing"] is None


def test_an_analysis_saves_its_progress_and_says_when_it_is_whole(monkeypatch):
    from app.services import intelligence_overview_sweep_worker as worker

    class Saved(Db):
        written: list = []

        def table(self, name):
            query = super().table(name)
            query.update = lambda value: (self.written.append(value), query)[1]
            query.is_ = query.lt = lambda *_a: query
            return query

    for answer, status in ((FINANCE["quickbooks"], "completed"), (TimeoutError("slow"), "partial")):
        db = Saved(intelligence_overview_sweeps=[{"id": "s", "org_id": ORG, "status": "queued"}],
                   intelligence_sweep_usage_ledger=[{"sweep_id": "s", "org_id": ORG, "state": "reserved"}],
                   connectors=[{"id": "c", "org_id": ORG, "type": "quickbooks", "name": "Books", "status": "active"}])
        db.written = []
        monkeypatch.setattr(worker, "load_connected_connectors", lambda *_a: [{"id": "c", "vendor": "quickbooks", "label": "Books", "executable": True}])
        monkeypatch.setattr(worker, "_settle_completed_sweep", lambda *_a: None)
        # The stand-in keeps one status, so let the claim's "running" filter pass.
        monkeypatch.setattr(Query, "eq", lambda self, key, value: self if key == "status" else Query_eq(self, key, value))
        company(monkeypatch, {"quickbooks": answer})
        assert worker.process_queued_sweep(db, {"id": "s", "org_id": ORG}, SimpleNamespace())["status"] == status
        assert db.written[1]["results"]["progress"] == {"reading": "QuickBooks", "done": 0, "total": 1, "apps": [{"app": "quickbooks", "label": "QuickBooks"}]}
        assert db.written[-1]["status"] == status and db.written[-1]["results"]["briefing"]["complete"] is (status == "completed")


Query_eq = Query.eq
