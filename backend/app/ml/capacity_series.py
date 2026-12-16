"""One strict organization-local daily ticket-volume series for the catalog model."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from math import isfinite
from typing import Any


def valid_volume(value: Any) -> bool:
    return type(value) in (int,float) and 0<=value<=2**53-1 and isfinite(value) and int(value)==value


def daily_capacity_series(rows: list[dict], org_id: str, *, today: date | None=None) -> list[dict]:
    today=today or datetime.now(timezone.utc).date()
    days: dict[date,set[float]]={}
    for row in rows:
        if (row.get("org_id")!=org_id or row.get("target_entity_type")!="organization"
            or row.get("target_entity_id")!=org_id or row.get("metric_name")!="ticket_volume"):
            continue
        try:
            dt=datetime.fromisoformat(str(row["measured_at"]).replace("Z","+00:00"))
            if not dt.tzinfo:
                continue
            day=dt.astimezone(timezone.utc).date()
        except (KeyError,ValueError,TypeError):
            continue
        value=row.get("metric_value_after")
        if today-timedelta(days=90)<=day<today and valid_volume(value):
            days.setdefault(day,set()).add(float(value))
    # Replays of identical observations do not increase sample count. Conflicts
    # or a missing calendar day end the contiguous series; no imputed zeros.
    result=[]
    day=today-timedelta(days=1)
    while day in days and len(days[day])==1:
        result.append({"date":day.isoformat(),"value":next(iter(days[day]))})
        day-=timedelta(days=1)
    return list(reversed(result))


def load_daily_capacity_series(client: Any, org_id: str, *, today: date | None=None) -> list[dict]:
    today=today or datetime.now(timezone.utc).date()
    rows=(client.table("agent_action_outcomes").select("org_id,target_entity_type,target_entity_id,metric_name,metric_value_after,measured_at")
          .eq("org_id",org_id).eq("target_entity_type","organization").eq("target_entity_id",org_id)
          .eq("metric_name","ticket_volume").gte("measured_at",(today-timedelta(days=90)).isoformat())
          .order("measured_at",desc=True).limit(1000).execute().data)
    # A full page may hide a conflicting measurement from the oldest returned
    # UTC day; refuse to train from a truncated corpus.
    if not isinstance(rows,list) or len(rows)>=1000:
        return []
    return daily_capacity_series(rows,org_id,today=today)
