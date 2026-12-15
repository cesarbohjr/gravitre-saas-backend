"""Planning-only qualified-contact trend from one complete governed search."""
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from hashlib import sha256
import json
import re
from typing import NamedTuple

from app.services.objective_comparable_windows import Slice, compare_windows

_STAGE = "lifecyclestage"
_TIMESTAMP = "hs_lifecyclestage_salesqualifiedlead_date"
_FIELDS = (_STAGE, _TIMESTAMP)
_SQL = "salesqualifiedlead"

class ContactCensusWindow(NamedTuple):
    begin: date
    split: date
    end: date


def contact_census_window(as_of, days):
    if type(as_of) is not date or type(days) is not int or not 1 <= days <= 90:
        return None
    split = as_of - timedelta(days=days)
    return ContactCensusWindow(split - timedelta(days=days), split, as_of)


def qualified_contact_filter(window):
    """Calendar boundaries are server-derived and compiled by the existing read catalog."""
    def millis(day):
        epoch = datetime(1970,1,1,tzinfo=UTC)
        return str((datetime.combine(day,time.min,UTC)-epoch)//timedelta(milliseconds=1))
    return [{"filters":[{"propertyName":_STAGE,"operator":"EQ","value":_SQL},
                        {"propertyName":_TIMESTAMP,"operator":"GTE","value":millis(window.begin)},
                        {"propertyName":_TIMESTAMP,"operator":"LT","value":millis(window.end)}]}]


def _qualified_day(raw):
    if not isinstance(raw,str) or not raw or len(raw)>40:
        return None
    try:
        if re.fullmatch(r"[0-9]{10,14}",raw):
            return (datetime(1970,1,1,tzinfo=UTC)+timedelta(milliseconds=int(raw))).date()
        instant=datetime.fromisoformat(raw.replace("Z","+00:00"))
        return instant.astimezone(UTC).date() if instant.utcoffset() is not None else None
    except (OverflowError,ValueError):
        return None


def qualified_contact_trend(payload, *, window, scope, connector, returned_connector, limit):
    if (not scope or not connector or connector!=returned_connector or not isinstance(payload,dict)
            or type(limit) is not int or not 1<=limit<=100):
        return None
    after=payload.get("paging")
    rows,total=payload.get("results"),payload.get("total")
    # Do not treat a capped search, ambiguous page or mixed cohort as a census.
    if (after not in (None,{}) or any(payload.get(key) is not None and payload.get(key) is not False
            for key in ("has_more","hasMore","truncated"))
            or any(payload.get(key) not in (None,"") for key in ("next","nextCursor","next_cursor"))
            or not isinstance(rows,list) or type(total) is not int
            or not 0<total==len(rows)<limit):
        return None
    ids,proofs=set(),[[],[]]
    for row in rows:
        if not isinstance(row,dict) or row.get("archived",False) is not False:
            return None
        key,properties=row.get("id"),row.get("properties")
        if (not isinstance(key,str) or not re.fullmatch(r"[1-9][0-9]{0,29}",key) or key in ids
                or not isinstance(properties,dict) or properties.get(_STAGE)!=_SQL):
            return None
        ids.add(key)
        day=_qualified_day(properties.get(_TIMESTAMP))
        if day is None or not window.begin<=day<window.end:
            return None
        slot=int(day>=window.split)
        proofs[slot].append(sha256(json.dumps([scope,connector,key,day.isoformat(),_SQL]).encode()).hexdigest())
    def measured(start,end,group):
        return Slice("hubspot",scope,"sales_qualified_leads","qualified_stage_entry_date","contacts",
                     start,end,True,Decimal(len(group)),Decimal(1),tuple(group))
    early,latest=measured(window.begin,window.split,proofs[0]),measured(window.split,window.end,proofs[1])
    result=compare_windows(early,latest)
    if result.get("status")!="observed":
        return None
    return {"metricKey":early.metric,"method":early.method,"unit":early.unit,"direction":result["direction"],
            "earlier":{"start":early.start.isoformat(),"endExclusive":early.end_exclusive.isoformat(),"count":len(proofs[0])},
            "later":{"start":latest.start.isoformat(),"endExclusive":latest.end_exclusive.isoformat(),"count":len(proofs[1])}}
