"""The list of who was due to renew, kept with a briefing and found again a month later. Through PostgREST and PostgreSQL."""
from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.services import intelligence_overview_sweep_worker as worker
from app.services.business_assessment import Reading
from app.services.renewals import DEFINITION
from tests.db.pg_harness import pg_cluster, requires_pg
from tests.db.test_memory_candidate_decisions_pg import BEFORE, BINARY, ORG, connect  # noqa: F401 - a fixture
from tests.services.test_business_assessment import NOW

pytestmark = [requires_pg, pytest.mark.skipif(not BINARY, reason="needs PostgREST")]
OTHER = "90000000-0000-4000-8000-000000000009"


@pytest.fixture(scope="module")
def pg():
    with pg_cluster(BEFORE, f"""INSERT INTO public.organizations VALUES ('{OTHER}');
        CREATE TABLE public.intelligence_overview_sweeps (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, status text NOT NULL, results jsonb NOT NULL DEFAULT '{{}}', created_at timestamptz NOT NULL);
        GRANT USAGE ON SCHEMA public TO service_role; GRANT ALL ON ALL TABLES IN SCHEMA public TO service_role;""") as server:
        yield server


def test_a_later_briefing_counts_the_customers_an_earlier_one_listed(pg, connect, monkeypatch):  # noqa: F811
    db = connect()
    ago = lambda days: (NOW - timedelta(days=days)).isoformat()  # noqa: E731

    def kept(days, plan, org=ORG, status="completed"):
        due = [{"id": "cus", "connector": "c", "plans": [{"id": plan, "due": ago(days - 20)}]}]
        db.table("intelligence_overview_sweeps").insert({"org_id": org, "status": status, "created_at": ago(days), "results": {"briefing": {
            "metrics": ["not read"], "renewals": {"definition": DEFINITION, "from": ago(days), "to": ago(days - 30), "due": due}}}}).execute()

    kept(34, "theirs", OTHER)
    kept(33.5, "didnt_finish", status="failed")
    kept(10, "not_over")
    db.table("intelligence_overview_sweeps").insert({"org_id": ORG, "status": "partial", "created_at": ago(34), "results": {}}).execute()
    row = {"customer_id": "cus", "state": "active", "began": NOW - timedelta(days=15), "until": NOW + timedelta(days=90), "created": NOW - timedelta(days=900), "ended": None,
           "trial": False, "trial_now": False, "leaving": False, "paused": False, "invoiced": False, "name": None, "email": None, "amount": None, "currency": "USD"}
    readings = [Reading("stripe", "Stripe subscriptions", "customers", "subscriptions", [{**row, "id": "mine"}], connector="c")]

    class Ranker:
        def __init__(self, _settings): pass

    monkeypatch.setattr("app.services.recommendation_quality_engine.RecommendationQualityEngine", Ranker)
    look = lambda: worker._renewals(db, SimpleNamespace(), ORG, readings, [{"id": "c", "vendor": "stripe", "executable": True}], NOW)["last"]  # noqa: E731
    assert look()["how"] == "billing"  # None of those is this workspace's finished list with its dates gone by.
    kept(35, "mine")
    assert look() == {"renewed": 1, "ended": 0, "pending": 0, "unknown": 0, "total": 1, "from": ago(35), "to": ago(5), "how": "same_customers"}
    db.table("intelligence_overview_sweeps").insert({"org_id": ORG, "status": "completed", "created_at": ago(33), "results": {"briefing": {"deliveries": {"due": ["an order"]}}}}).execute()
    assert [r["deliveries"] for r in worker._kept_lists(db, ORG, "deliveries", NOW, 45) if r["deliveries"]] == [{"due": ["an order"]}]
