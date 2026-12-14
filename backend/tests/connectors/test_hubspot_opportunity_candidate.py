"""The discovery path uses real HubSpot HTTP serialization against the local CRM fixture."""
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.connectors import hubspot
from app.connectors.hubspot_opportunity_candidate import read_opportunity_candidate

FIXTURE = Path(__file__).resolve().parents[3] / "docs/delivery/m1-scenario-s2/fixture"
NOW = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)


@pytest.fixture
def crm(monkeypatch):
    monkeypatch.syspath_prepend(str(FIXTURE))
    from s2_crm_fixture_server import start

    server, state = start(as_of=NOW, tokens={"synthetic": "acme", "second": "other"}, case="P")
    monkeypatch.setattr(hubspot, "HUBSPOT_API_BASE", f"http://127.0.0.1:{server.server_port}")
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()


def test_one_verified_completed_meeting_yields_exact_contact_without_writes(crm):
    result = read_opportunity_candidate("synthetic", "conn-test", now=NOW)
    assert result["selection_reason"] == "verified", result
    assert result["opportunity_candidate"] == {
        "meeting_id": "9400001", "contact_id": "9300001", "title": "SYNTHETIC Northwind Logistics discovery call",
        "connector_id": "conn-test", "vendor": "hubspot", "baseline_deals": 0,
    }
    assert read_opportunity_candidate("second", "other-conn", now=NOW)["opportunity_candidate"] is None
    assert not crm.snapshot()["writes"]


@pytest.mark.parametrize("alter", ["not_completed", "two_meetings", "two_contacts", "not_qualified", "has_deal"])
def test_poor_or_ambiguous_evidence_never_yields_a_writable_contact(crm, alter):
    import copy

    with crm.lock:
        tenant = crm.data["acme"]
        meeting, = tenant["meetings"]
        if alter == "not_completed":
            meeting["properties"]["hs_meeting_outcome"] = "CANCELED"
        elif alter == "two_meetings":
            tenant["meetings"].append({**copy.deepcopy(meeting), "id": "9400002"})
        elif alter == "two_contacts":
            meeting["association_index"]["contact"].append("9300002")
        elif alter == "not_qualified":
            next(c for c in tenant["contacts"] if c["id"] == "9300001")["properties"]["lifecyclestage"] = "lead"
        else:
            tenant["deals"][0]["association_index"] = {"contact": ["9300001"]}
    result = read_opportunity_candidate("synthetic", "conn-test", now=NOW)
    assert result["opportunity_candidate"] is None and result["results"] == []
    assert not crm.snapshot()["writes"]
