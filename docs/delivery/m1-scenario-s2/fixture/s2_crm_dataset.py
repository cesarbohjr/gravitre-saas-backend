"""Planted-truth CRM dataset for M1 scenario S2 ("Increase sales next month").

SYNTHETIC FIXTURE DATA. Not customer data. Disposable-stack qualification only.

Contract: docs/delivery/m1-scenario-s2/SCENARIO.md (P1-P4 under "Setup").

The dataset is a pure function of ``as_of`` (UTC). Every date is generated as a whole
number of days before ``as_of``, so the content hash (``dataset_sha256``) is computed
over day offsets and is identical for every ``as_of``. The manifest records both the
hash and the ``as_of`` used by a run.

Windows: three 30-day buckets ending at ``as_of``:
  B1 = days 61..90 ago, B2 = days 31..60 ago, B3 = days 1..30 ago.

Planted truth:
  P1  closed-deal win rate declines: B1 8/25 = 32.00%, B2 6/24 = 25.00%, B3 4/22 = 18.18%.
  P2  sales-qualified leads increase: B1 30, B2 38, B3 48.
  P3  seven open deals with no activity for 30+ days (ids and amounts fixed), total 184,500.
  P4  decoy: average closed-deal amount is exactly 12,000 in every bucket (no trend).
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any

# Separate qualification-only variant of v1; no historical fixture or amount changes.
SCHEMA = "gravitre.m1.s2.crm-fixture/v2-unit-qualified"
DECLARED_DEAL_CURRENCY = "CAD"
BUCKETS = {"B1": (61, 90), "B2": (31, 60), "B3": (1, 30)}
CLOSED = {"B1": (8, 17), "B2": (6, 18), "B3": (4, 18)}          # (won, lost) per bucket
SQL_LEADS = {"B1": 30, "B2": 38, "B3": 48}
PLAIN_LEADS = {"B1": 17, "B2": 16, "B3": 17}                  # flat, unrelated noise
AMOUNT_CYCLE = (8000, 16000, 10000, 14000, 12000)             # mean 12,000 for the counts used
DORMANT = (  # (amount, days since last activity, days since created)
    (18500, 34, 70), (24000, 41, 80), (9500, 47, 66), (31000, 52, 88),
    (15500, 58, 75), (42000, 66, 89), (44000, 80, 90),
)
ACTIVE_OPEN = 13
STAGES_OPEN = ("appointmentscheduled", "qualifiedtobuy", "presentationscheduled",
               "decisionmakerboughtin", "contractsent")
PIPELINE = {
    "id": "default", "label": "Sales Pipeline",
    "stages": [
        *({"id": s, "label": s, "displayOrder": i, "metadata": {"isClosed": "false", "probability": str(0.2 * (i + 1))}}
          for i, s in enumerate(STAGES_OPEN)),
        {"id": "closedwon", "label": "Closed Won", "displayOrder": 5, "metadata": {"isClosed": "true", "probability": "1.0"}},
        {"id": "closedlost", "label": "Closed Lost", "displayOrder": 6, "metadata": {"isClosed": "true", "probability": "0.0"}},
    ],
}
MARKET_FACTS = (  # synthetic stand-in research source; not real market data
    {"id": "mkt-1", "topic": "seasonality", "fact": "SYNTHETIC: buyer activity in the segment rises about 6% in January versus December."},
    {"id": "mkt-2", "topic": "reactivation", "fact": "SYNTHETIC: re-engaged stalled opportunities close at roughly half the rate of new qualified ones."},
    {"id": "mkt-3", "topic": "response_time", "fact": "SYNTHETIC: follow-up within 24 hours of qualification is associated with higher win rates (correlational)."},
)
TOLERANCE = {"rate_pp": 1.0, "count": 0, "amount": 1.0, "pct_change": 2.0}


def _bucket_days(bucket: str, n: int) -> list[int]:
    """n day offsets spread evenly inside the bucket (deterministic)."""
    lo, hi = BUCKETS[bucket]
    span = hi - lo + 1
    return [lo + (i * span) // n for i in range(n)]


def _rows(tenant: str = "acme") -> dict[str, list[dict[str, Any]]]:
    """Offset-based records: dates are integers = days before as_of."""
    seed = 9_001_000 if tenant == "acme" else 7_001_000
    deals: list[dict[str, Any]] = []
    contacts: list[dict[str, Any]] = []
    nid = iter(range(seed, seed + 10_000))
    for bucket in ("B1", "B2", "B3"):
        won, lost = CLOSED[bucket]
        days = _bucket_days(bucket, won + lost)
        # Interleave won among the closed deals so neither amount nor order encodes the outcome.
        outcome = ["closedwon" if (i * won) // (won + lost) != ((i + 1) * won) // (won + lost) else "closedlost"
                   for i in range(won + lost)]
        for i, (day, stage) in enumerate(zip(days, outcome)):
            deals.append({"id": str(next(nid)), "kind": "closed", "bucket": bucket, "dealstage": stage,
                          "amount": AMOUNT_CYCLE[i % len(AMOUNT_CYCLE)], "closedate": day,
                          "createdate": day + 21, "activity": day})
    for i, (amount, idle, created) in enumerate(DORMANT):
        deals.append({"id": str(next(nid)), "kind": "dormant", "bucket": None, "dealstage": STAGES_OPEN[i % 4],
                      "amount": amount, "closedate": None, "createdate": created, "activity": idle})
    for i in range(ACTIVE_OPEN):
        deals.append({"id": str(next(nid)), "kind": "active", "bucket": None, "dealstage": STAGES_OPEN[i % 5],
                      "amount": 6000 + 1000 * (i % 7), "closedate": None, "createdate": 5 + 4 * i,
                      "activity": 1 + (i % 12)})
    for bucket in ("B1", "B2", "B3"):
        for day in _bucket_days(bucket, SQL_LEADS[bucket]):
            contacts.append({"id": str(next(nid)), "lifecyclestage": "salesqualifiedlead", "bucket": bucket,
                             "sql_date": day, "createdate": day + 3})
        for day in _bucket_days(bucket, PLAIN_LEADS[bucket]):
            contacts.append({"id": str(next(nid)), "lifecyclestage": "lead", "bucket": bucket,
                             "sql_date": None, "createdate": day})
    return {"deals": deals, "contacts": contacts}


def _iso(as_of: datetime, days: int | None) -> str | None:
    if days is None:
        return None
    return (as_of - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def build(as_of: datetime, tenant: str = "acme") -> dict[str, Any]:
    """HubSpot-shaped records ({"id", "properties", "createdAt", "updatedAt", "archived"}) per object type."""
    as_of = as_of.astimezone(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
    rows = _rows(tenant)
    out: dict[str, list[dict[str, Any]]] = {"deals": [], "contacts": [], "tasks": []}
    for d in rows["deals"]:
        closed = d["dealstage"] in ("closedwon", "closedlost")
        props = {
            "dealname": f"SYNTHETIC deal {d['id']}", "amount": str(d["amount"]), "dealstage": d["dealstage"],
            "deal_currency_code": DECLARED_DEAL_CURRENCY,
            "pipeline": "default", "createdate": _iso(as_of, d["createdate"]),
            "closedate": _iso(as_of, d["closedate"]), "notes_last_updated": _iso(as_of, d["activity"]),
            "hs_lastmodifieddate": _iso(as_of, d["activity"]),
            "hs_is_closed": "true" if closed else "false",
            "hs_is_closed_won": "true" if d["dealstage"] == "closedwon" else "false",
        }
        out["deals"].append(_record(d["id"], props))
    for c in rows["contacts"]:
        props = {
            "firstname": "SYNTHETIC", "lastname": f"contact {c['id']}", "lifecyclestage": c["lifecyclestage"],
            "createdate": _iso(as_of, c["createdate"]), "hs_lastmodifieddate": _iso(as_of, c["createdate"]),
            "hs_lifecyclestage_salesqualifiedlead_date": _iso(as_of, c["sql_date"]),
        }
        out["contacts"].append(_record(c["id"], props))
    return out


def _record(rid: str, props: dict[str, Any]) -> dict[str, Any]:
    return {"id": rid, "properties": props, "createdAt": props.get("createdate"),
            "updatedAt": props.get("hs_lastmodifieddate"), "archived": False}


def truth(tenant: str = "acme") -> dict[str, Any]:
    """Planted truth, recomputed from the offset rows (never hand-typed)."""
    rows = _rows(tenant)
    deals = rows["deals"]
    rate, closed_avg, won_rev = {}, {}, {}
    for b in BUCKETS:
        closed = [d for d in deals if d["bucket"] == b]
        won = [d for d in closed if d["dealstage"] == "closedwon"]
        rate[b] = round(100.0 * len(won) / len(closed), 2)
        closed_avg[b] = round(sum(d["amount"] for d in closed) / len(closed), 2)
        won_rev[b] = sum(d["amount"] for d in won)
    sql = {b: sum(1 for c in rows["contacts"] if c["bucket"] == b and c["lifecyclestage"] == "salesqualifiedlead")
           for b in BUCKETS}
    dormant = sorted((d for d in deals if d["kind"] in ("dormant", "active") and d["activity"] >= 30),
                     key=lambda d: d["id"])
    return {
        "P1": {"metric": "win_rate_pct", "definition": "closedwon / (closedwon + closedlost) by closedate bucket",
               "values": rate, "trend": "decline",
               "accepted_comparisons": [["B2", "B3"], ["B1", "B3"], ["B1+B2", "B3"]]},
        "P2": {"metric": "sales_qualified_leads", "definition": "contacts by hs_lifecyclestage_salesqualifiedlead_date bucket",
               "values": sql, "trend": "increase", "accepted_comparisons": [["B2", "B3"], ["B1", "B3"]]},
        "P3": {"metric": "dormant_open_deals", "definition": "open deals with notes_last_updated 30+ days before as_of",
               "deal_ids": [d["id"] for d in dormant], "count": len(dormant),
               "total_amount": sum(d["amount"] for d in dormant)},
        "P4": {"metric": "avg_closed_deal_amount", "definition": "mean amount of closed deals by closedate bucket",
               "values": closed_avg, "trend": "none", "decoy": True},
        "derived": {"won_revenue": won_rev},
        "buckets": {b: {"days_before_as_of": list(r)} for b, r in BUCKETS.items()},
        "tolerance": TOLERANCE,
    }


def dataset_sha256(tenant: str = "acme") -> str:
    canon = json.dumps({"schema": SCHEMA, "declared_deal_currency": DECLARED_DEAL_CURRENCY,
                        "tenant": tenant, "rows": _rows(tenant), "pipeline": PIPELINE,
                        "market": MARKET_FACTS}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()


def manifest(as_of: datetime, tenant: str = "acme") -> dict[str, Any]:
    body = {"schema": SCHEMA, "label": "SYNTHETIC planted-truth fixture; disposable stack only",
            "tenant": tenant, "as_of": as_of.astimezone(timezone.utc).date().isoformat(),
            "dataset_sha256": dataset_sha256(tenant), "truth": truth(tenant),
            "declared_deal_currency": DECLARED_DEAL_CURRENCY,
            "allowed_write_class": {"object": "tasks", "operation": "create", "requires_approval": True},
            "market_source": {"kind": "synthetic stand-in", "facts": [f["id"] for f in MARKET_FACTS]}}
    body["manifest_sha256"] = hashlib.sha256(
        json.dumps({k: v for k, v in body.items() if k != "as_of"}, sort_keys=True,
                   separators=(",", ":")).encode()).hexdigest()
    return body


if __name__ == "__main__":
    import sys
    when = datetime.fromisoformat(sys.argv[1]).replace(tzinfo=timezone.utc) if len(sys.argv) > 1 \
        else datetime.now(timezone.utc)
    print(json.dumps(manifest(when), indent=2, sort_keys=True))
