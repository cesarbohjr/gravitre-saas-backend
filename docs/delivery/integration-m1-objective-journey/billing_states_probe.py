"""Offline billing readback: pending and confirmed states via signed Stripe webhooks.

Disposable signing secret, no Stripe key, and a Stripe HTTP client that records and
refuses every call, so any provider call is visible and fails the probe.
Events are fixtures written here (labelled), signed with the disposable secret and
delivered to the registered webhook route; readback is through the signed-in routes.
"""
import hashlib, hmac, json, os, time
from pathlib import Path
from uuid import uuid4
import httpx

config = json.loads(Path(os.environ["MSP_LOCAL_CONFIG"]).read_text())
base = config["API_URL"]
SECRET = "whsec_disposable_" + uuid4().hex
for k, v in {"SUPABASE_URL": base, "SUPABASE_SERVICE_ROLE_KEY": config["SERVICE_ROLE_KEY"],
             "SUPABASE_ANON_KEY": config["ANON_KEY"], "SUPABASE_JWT_SECRET": config["JWT_SECRET"],
             "DISABLE_CONNECTORS": "true", "STRIPE_SECRET_KEY": "", "STRIPE_WEBHOOK_SECRET": SECRET,
             "APP_ENV": "dev"}.items():
    os.environ[k] = v

import stripe  # noqa: E402
provider_calls = []


import stripe._http_client as _sh  # noqa: E402


def _refuse(self, method, url, *args, **kwargs):
    provider_calls.append((method, url))
    raise stripe.APIConnectionError("probe: provider calls are refused")


for _name in ("request_with_retries", "request_stream_with_retries", "request", "request_stream"):
    setattr(_sh.HTTPClient, _name, _refuse)
for _cls in (_sh.RequestsClient, _sh.HTTPXClient, _sh.UrllibClient, _sh.PycurlClient, _sh.UrlFetchClient):
    for _name in ("request", "request_stream", "request_with_retries", "request_stream_with_retries"):
        setattr(_cls, _name, _refuse)

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from app.routers import billing  # noqa: E402
from app.routers.org import organizations_router  # noqa: E402
from app.routers.webhooks import stripe as stripe_webhooks  # noqa: E402

api = FastAPI()
for r in (organizations_router, billing.router, stripe_webhooks.router):
    api.include_router(r)
http = TestClient(api, raise_server_exceptions=False)
results = []


def check(name, ok, detail):
    results.append({"check": name, "pass": bool(ok), "detail": detail})
    print(("PASS " if ok else "FAIL ") + name, json.dumps(detail, default=str)[:500])


def ident():
    login = {"email": f"int-{uuid4().hex}@example.test", "password": uuid4().hex}
    with httpx.Client(base_url=base, headers={"apikey": config["ANON_KEY"]}, trust_env=False) as c:
        c.post("/auth/v1/signup", json=login)
        tok = c.post("/auth/v1/token", params={"grant_type": "password"}, json=login).json()["access_token"]
    h = {"Authorization": "Bearer " + tok}
    h["x-org-id"] = http.get("/api/organizations", headers=h).json()["organizations"][0]["id"]
    return h


def deliver(event, secret=SECRET):
    payload = json.dumps(event, separators=(",", ":"))
    t = int(time.time())
    sig = hmac.new(secret.encode(), f"{t}.{payload}".encode(), hashlib.sha256).hexdigest()
    return http.post("/api/webhooks/stripe", content=payload,
                     headers={"stripe-signature": f"t={t},v1={sig}", "content-type": "application/json"})


def sub_event(kind, org, status, sub_id, cust_id, period_end):
    return {"id": "evt_fixture_" + uuid4().hex, "object": "event", "type": kind, "api_version": "2024-06-20",
            "created": int(time.time()), "livemode": False,
            "data": {"object": {"id": sub_id, "object": "subscription", "customer": cust_id, "status": status,
                                "current_period_start": int(time.time()), "current_period_end": period_end,
                                "cancel_at_period_end": False, "metadata": {"org_id": org, "plan_code": "node"},
                                "items": {"object": "list", "data": [{"quantity": 1, "price": {"id": "price_fixture_node"}}]}}}}


def read(h):
    out = {}
    for path in ("/api/billing", "/api/billing/status", "/api/billing/invoices"):
        r = http.get(path, headers=h)
        out[path] = (r.status_code, r.json() if r.headers.get("content-type", "").startswith("application/json") else r.text[:200])
    return out


def fields(body, keys):
    found = {}
    def walk(o, p=""):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in keys and not isinstance(v, (dict, list)):
                    found[f"{p}.{k}"] = v
                walk(v, f"{p}.{k}")
        elif isinstance(o, (list, tuple)):
            for i, v in enumerate(o):
                walk(v, f"{p}[{i}]")
    walk(body)
    return found


KEYS = {"billingState", "tier", "canAccessApp", "daysRemainingInTrial", "status", "billing_status", "billingStatus", "subscriptionStatus", "subscription_status", "plan", "plan_code",
        "planCode", "stripe_subscription_id", "stripeSubscriptionId", "isPaid", "paid", "hasActiveSubscription",
        "current_period_end", "currentPeriodEnd", "trialEndsAt"}
a, b = ident(), ident()
org_a, org_b = a["x-org-id"], b["x-org-id"]
sub_id, cust_id = "sub_fixture_" + uuid4().hex[:14], "cus_fixture_" + uuid4().hex[:14]
period_end = int(time.time()) + 30 * 86400
before_b = read(b)
Path(os.environ.get("PROBE_LOG","x")+".before_b.json").write_text(json.dumps(before_b, indent=1, default=str))

# Signature boundary
bad = deliver(sub_event("customer.subscription.created", org_a, "active", sub_id, cust_id, period_end), secret="whsec_wrong")
check("unsigned/wrong-secret event refused", bad.status_code == 400, {"status": bad.status_code})
after_bad = read(a)
check("refused event changed nothing", "sub_fixture" not in json.dumps(after_bad), fields(after_bad, KEYS))

# Pending: subscription created incomplete (first invoice not yet paid)
pend = sub_event("customer.subscription.created", org_a, "incomplete", sub_id, cust_id, period_end)
r = deliver(pend)
check("pending event accepted", r.status_code == 200, {"status": r.status_code, "body": r.text[:200]})
pending_view = read(a)
Path(os.environ.get("PROBE_LOG","x")+".pending.json").write_text(json.dumps(pending_view, indent=1, default=str))
pv = fields(pending_view, KEYS)
print("PENDING_VIEW", json.dumps(pv, default=str))
flat = json.dumps(pending_view).lower()
check("pending view does not claim paid/active", not any(f'"{w}"' in flat for w in ("active", "paid", "succeeded", "settled")),
      pv)
check("pending view shows pending/incomplete", any(str(v).lower() in ("pending", "incomplete") for v in pv.values()), pv)
replay = deliver(pend)
check("replayed pending event is not reapplied", replay.status_code == 200 and "already_processed" in replay.text,
      {"status": replay.status_code, "body": replay.text[:120]})

# Confirmed: subscription updated active, then invoice.paid
r = deliver(sub_event("customer.subscription.updated", org_a, "active", sub_id, cust_id, period_end))
check("confirmed event accepted", r.status_code == 200, {"status": r.status_code})
inv = {"id": "evt_fixture_" + uuid4().hex, "object": "event", "type": "invoice.paid", "created": int(time.time()),
       "livemode": False, "data": {"object": {"id": "in_fixture_" + uuid4().hex[:14], "object": "invoice",
       "customer": cust_id, "subscription": sub_id, "status": "paid", "amount_paid": 7900, "currency": "usd",
       "number": "FIXTURE-0001", "metadata": {"org_id": org_a}}}}
r = deliver(inv)
check("invoice.paid accepted", r.status_code == 200, {"status": r.status_code})
confirmed_view = read(a)
Path(os.environ.get("PROBE_LOG","x")+".confirmed.json").write_text(json.dumps(confirmed_view, indent=1, default=str))
cv = fields(confirmed_view, KEYS)
print("CONFIRMED_VIEW", json.dumps(cv, default=str))
check("confirmed view shows active", any(str(v).lower() == "active" for v in cv.values()), cv)
invoices = confirmed_view["/api/billing/invoices"]
check("receipt list after invoice.paid (offline)", invoices[0] == 200, {"invoices": invoices[1]})

# Late event must not regress; cross-workspace isolation
late = sub_event("customer.subscription.updated", org_a, "incomplete", sub_id, cust_id, period_end)
late["created"] -= 3600
r = deliver(late)
late_view = fields(read(a), KEYS)
print("AFTER_LATE_INCOMPLETE", json.dumps(late_view, default=str))
results.append({"observation": "older incomplete event delivered after active", "view": late_view})
after_b = read(b)
Path(os.environ.get("PROBE_LOG","x")+".after_b.json").write_text(json.dumps(after_b, indent=1, default=str))
STABLE = {"status", "billing_status", "billingStatus", "billingState", "planCode", "stripe_subscription_id", "tier"}
check("other workspace unchanged", fields(after_b, STABLE) == fields(before_b, STABLE) and "fixture" not in json.dumps(after_b),
      {"b": fields(after_b, STABLE)})
for path in ("/api/billing", "/api/billing/status", "/api/billing/invoices"):
    x = http.get(path, headers={**b, "x-org-id": org_a})
    check(f"B cannot read A {path}", x.status_code == 403, {"status": x.status_code})

import psycopg  # noqa: E402
with psycopg.connect(config["DB_URL"], autocommit=True) as db:
    ev = db.execute("select event_type from billing_events where org_id=%s order by created_at", (org_a,)).fetchall()
results.append({"diagnostic_billing_events": [e[0] for e in ev]})
print("DIAG billing_events", [e[0] for e in ev])
check("no provider (Stripe) calls", not provider_calls, {"calls": provider_calls})
Path(os.environ.get("PROBE_LOG", "billing-states.json")).write_text(json.dumps(results, indent=2, default=str))
