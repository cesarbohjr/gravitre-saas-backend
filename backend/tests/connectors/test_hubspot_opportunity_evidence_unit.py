"""Validate the read-only CRM opportunity evidence before it can be offered to a reviewer."""
from datetime import datetime, timezone

import pytest

from app.connectors import hubspot
from app.connectors.hubspot_opportunity_candidate import read_opportunity_candidate


@pytest.mark.parametrize(
    ("condition", "expected"),
    [("complete", "verified"), ("ambiguous", "no_unique_completed_meeting"),
     ("incomplete", "meeting_search_incomplete"), ("different_meeting", "meeting_readback_not_verified"),
     ("several_contacts", "no_unique_meeting_contact"), ("unqualified", "contact_not_verified_qualified"),
     ("existing_deal", "contact_deal_absence_not_verified")],
)
def test_opportunity_evidence_is_read_only_and_requires_an_exact_qualified_contact(monkeypatch, condition, expected):
    now = datetime(2026, 12, 14, tzinfo=timezone.utc)
    properties = {"hs_meeting_outcome": "COMPLETED", "hs_meeting_start_time": "2026-12-12T18:00:00Z",
                  "hs_meeting_title": "Fixture meeting"}
    row = {"id": "123", "properties": properties}
    rows = [row, {**row, "id": "124"}] if condition == "ambiguous" else [row]
    links = [{"id": "345"}] + ([{"id": "346"}] if condition == "several_contacts" else [])
    seen = []

    def meetings(token, **kwargs):
        assert token == "test-token" and kwargs["max_records"] == 2
        seen.append("meetings")
        return {"results": rows, "total": len(rows), "truncated": condition == "incomplete"}

    def meeting(token, ident):
        assert token == "test-token" and ident == "123"
        seen.append("meeting")
        return {**row, "id": "125" if condition == "different_meeting" else ident,
                "associations": {"contacts": {"results": links}}}

    def contact(token, *, contact_id, properties):
        assert token == "test-token" and contact_id == "345" and properties == ["lifecyclestage"]
        seen.append("contact")
        stage = "lead" if condition == "unqualified" else "salesqualifiedlead"
        return {"id": contact_id, "properties": {"lifecyclestage": stage}}

    def deals(token, kind, *, filter_groups, properties, max_records):
        assert token == "test-token" and kind == "deals" and max_records == 1
        assert filter_groups == [hubspot.association_filter_group("contacts", "345")]
        seen.append("deals")
        rows = [{"id": "999"}] if condition == "existing_deal" else []
        return {"results": rows, "total": len(rows), "truncated": False}

    for name, fn in {"search_meetings": meetings, "get_meeting": meeting, "get_contact": contact,
                     "search_crm_objects_all": deals}.items():
        monkeypatch.setattr(hubspot, name, fn)

    result = read_opportunity_candidate("test-token", "connection-1", now=now)
    assert result["selection_reason"] == expected
    if expected == "verified":
        assert result["opportunity_candidate"] == {
            "meeting_id": "123", "contact_id": "345", "title": "Fixture meeting",
            "connector_id": "connection-1", "vendor": "hubspot", "baseline_deals": 0,
        }
        assert seen == ["meetings", "meeting", "contact", "deals"]
    else:
        assert result["results"] == [] and result["opportunity_candidate"] is None
