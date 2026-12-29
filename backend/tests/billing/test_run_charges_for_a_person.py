"""A run charge nobody but a person can decide on is shown to a platform admin until one of them settles it."""
from __future__ import annotations

from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException

from app.auth.dependencies import require_platform_admin
from app.outcome_packs.memory_store import MemoryStore
from app.routers import billing

FOUNDER = {"user_id": str(uuid4())}
RUN = [str(uuid4()) for _ in range(4)]


class Store(MemoryStore):
    def table(self, name):
        query = super().table(name)
        query.is_ = lambda column, _null: query.filters.append(lambda row: row.get(column) is None) or query
        return query


@pytest.fixture
def db(monkeypatch):
    made = Store()
    made.tables["run_charge_reversals"] = [
        {"run_id": run, "org_id": "org", "outcome": outcome, "reason": "why", "created_at": f"2026-12-2{n}", "settled_at": settled, "settled_by": None}
        for n, (run, outcome, settled) in enumerate(zip(RUN, ["held", "refund_due", "reversed", "held"], [None, None, None, "2026-12-28"]))]
    made.tables.update({"billing_safety_alerts": [], "billing_reconciliation_runs": [], "usage_tracking": [], "overage_usage": []})
    made.said = []
    monkeypatch.setattr(billing, "shared_service_client", lambda *_a: made)
    monkeypatch.setattr(billing, "write_audit_event", lambda _c, **kw: made.said.append(kw))
    return made


def settle(run, note="Refunded by hand"):
    return billing.settle_run_charge(UUID(run), billing.RunChargeSettledRequest(note=note), FOUNDER, SimpleNamespace())


def waiting(db):
    return [r["run_id"] for r in billing._run_charges_for_a_person(db)]


def test_a_charge_is_shown_until_it_is_settled_once(db):
    assert waiting(db) == RUN[:2]
    assert settle(RUN[1]) == {"settled": True}
    assert waiting(db) == RUN[:1]
    with pytest.raises(HTTPException) as again:
        settle(RUN[1])
    assert again.value.status_code == 404
    assert [(s["org_id"], s["actor_id"], s["action"], s["metadata"]) for s in db.said] == [
        ("org", FOUNDER["user_id"], "billing.run_charge.settled", {"outcome": "refund_due"})]  # The customer can read this one, so the note isn't in it.
    assert (db.tables["run_charge_reversals"][1]["settled_note"], db.tables["run_charge_reversals"][1]["settled_by"]) == ("Refunded by hand", FOUNDER["user_id"])
    assert not db.tables["usage_tracking"] and not db.tables["overage_usage"]  # Settling never changes a charge itself.


@pytest.mark.parametrize("run", [RUN[2], RUN[3], str(uuid4())], ids=["taken back already", "settled already", "unknown"])
def test_nothing_else_can_be_settled(db, run):
    with pytest.raises(HTTPException) as refused:
        settle(run)
    assert refused.value.status_code == 404 and not db.said


def test_spaces_are_not_a_note():
    with pytest.raises(ValueError):
        billing.RunChargeSettledRequest(note="      ")


def test_a_list_that_cannot_be_read_is_not_an_empty_one():
    assert billing._run_charges_for_a_person(SimpleNamespace(table=lambda _n: (_ for _ in ()).throw(ConnectionError()))) is None


def test_only_a_platform_admin_sees_or_settles_them():
    routes = {r.path: r for r in billing.router.routes}
    for path in ("/api/billing/admin/billing-safety", "/api/billing/admin/run-charges/{run_id}/settle", "/api/billing/admin/billing-alerts/{alert_id}/resolve"):
        assert require_platform_admin in [d.call for d in routes[path].dependant.dependencies], path


def test_an_alert_is_closed_once_with_what_was_found(db):
    alert = str(uuid4())
    db.tables["billing_safety_alerts"] = [{"id": alert, "org_id": "org", "kind": "stripe_webhook_failed", "occurrences": 2, "resolved_at": None}]

    def close(seen=2):
        return billing.resolve_billing_alert(UUID(alert), billing.BillingAlertClosedRequest(note="Sent again and fine", occurrences=seen), FOUNDER, SimpleNamespace())

    with pytest.raises(HTTPException):
        close(seen=1)  # It happened again after the page was opened.
    assert db.tables["billing_safety_alerts"][0]["resolved_at"] is None
    assert close() == {"resolved": True}
    row = db.tables["billing_safety_alerts"][0]
    assert row["resolved_at"] and (row["resolved_by"], row["resolved_note"]) == (FOUNDER["user_id"], "Sent again and fine")
    assert [(said["action"], said["org_id"], said["metadata"]) for said in db.said] == [("billing.alert.resolved", "org", {"kind": "stripe_webhook_failed"})]
    with pytest.raises(HTTPException) as again:
        close()
    assert again.value.status_code == 404
