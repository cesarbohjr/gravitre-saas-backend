"""Read-only evidence for one prospective CRM opportunity; never guess a contact."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from app.connectors import hubspot
from app.outcome_packs.predicates import parse_time

_RECENT_DAYS = 30
_ID = re.compile(r"[1-9][0-9]{0,18}")


def _id(value: Any) -> str | None:
    text = str(value) if type(value) in (str, int) else ""
    return text if _ID.fullmatch(text) else None


def _completed(properties: Any, since: datetime, now: datetime) -> bool:
    if not isinstance(properties, dict) or properties.get("hs_meeting_outcome") != "COMPLETED":
        return False
    try:
        when = parse_time(properties.get("hs_meeting_start_time"))
    except (OverflowError, OSError, ValueError):
        return False
    return when is not None and since <= when <= now


def _empty(reason: str) -> dict[str, Any]:
    return {"results": [], "opportunity_candidate": None, "selection_reason": reason}


def read_opportunity_candidate(token: str, connector_id: str, *, now: datetime | None = None) -> dict[str, Any]:
    """One recent completed meeting, one qualified contact, no existing deal, on one connection.

    Query a bounded window with a two-result ceiling. A truncated, malformed or ambiguous read
    is not an authorization to choose one of the records. Other CRM actions are unchanged.
    """
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(days=_RECENT_DAYS)
    page = hubspot.search_meetings(token, max_records=2, filter_groups=[{"filters": [
        {"propertyName": "hs_meeting_start_time", "operator": "GTE", "value": str(int(since.timestamp() * 1000))},
        {"propertyName": "hs_meeting_start_time", "operator": "LTE", "value": str(int(now.timestamp() * 1000))},
        {"propertyName": "hs_meeting_outcome", "operator": "EQ", "value": "COMPLETED"},
    ]}])
    rows = page.get("results")
    if page.get("truncated") is not False or not isinstance(rows, list) or page.get("total") != len(rows):
        return _empty("meeting_search_incomplete")
    if len(rows) != 1 or not isinstance(rows[0], dict):
        return _empty("no_unique_completed_meeting")
    meeting_id = _id(rows[0].get("id"))
    if not meeting_id or not _completed(rows[0].get("properties"), since, now):
        return _empty("meeting_search_not_verified")
    meeting = hubspot.get_meeting(token, meeting_id)
    props = meeting.get("properties")
    if _id(meeting.get("id")) != meeting_id or not _completed(props, since, now):
        return _empty("meeting_readback_not_verified")
    title = props.get("hs_meeting_title")
    if not isinstance(title, str) or not title.strip() or len(title) > 255:
        return _empty("meeting_title_not_verified")
    groups = meeting.get("associations")
    contacts = groups.get("contacts") if isinstance(groups, dict) else None
    linked = contacts.get("results") if isinstance(contacts, dict) else None
    if (not isinstance(linked, list) or len(linked) != 1 or contacts.get("paging")
            or not isinstance(linked[0], dict)):
        return _empty("no_unique_meeting_contact")
    contact_id = _id(linked[0].get("id"))
    if not contact_id:
        return _empty("no_unique_meeting_contact")
    contact = hubspot.get_contact(token, contact_id=contact_id, properties=["lifecyclestage"])
    contact_props = contact.get("properties")
    if (_id(contact.get("id")) != contact_id or not isinstance(contact_props, dict)
            or contact_props.get("lifecyclestage") != "salesqualifiedlead"):
        return _empty("contact_not_verified_qualified")
    existing = hubspot.search_crm_objects_all(
        token, "deals", filter_groups=[hubspot.association_filter_group("contacts", contact_id)],
        properties=["dealname"], max_records=1)
    if existing.get("truncated") is not False or existing.get("total") != 0 or existing.get("results") != []:
        return _empty("contact_deal_absence_not_verified")
    return {"results": [{"id": meeting_id, "properties": {"hs_meeting_title": title}}],
            "opportunity_candidate": {"meeting_id": meeting_id, "contact_id": contact_id,
                                      "title": title, "connector_id": connector_id, "vendor": "hubspot",
                                      "baseline_deals": 0},
            "selection_reason": "verified"}
