"""Read-only operational estimates from the existing scheduled-run and quota ledgers.

No model training, inferred business outcomes, provider calls, or budget mutations.
The same measured-duration helper supports bounded optional scheduler ordering.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from math import ceil, isfinite
from statistics import median
from typing import Any

from app.workflows.cron import expand_cron_occurrences, is_once_schedule, normalize_cron_expression, resolve_timezone
from apscheduler.triggers.cron import CronTrigger

MIN_DURATION_SAMPLES = 5
MAX_HISTORY = 500
MAX_SCHEDULES = 200
MAX_CALENDAR_OCCURRENCES = 241
ACTIVE_STATES = ("running", "verifying", "pending_approval", "awaiting_approval", "paused")


def _timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo else None
    except ValueError:
        return None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return float(value) if isfinite(value) and value >= 0 else None
    except OverflowError:
        return None


def duration_estimates(rows: list[dict], *, org_id: str, environment: str, now: datetime) -> dict[str, dict]:
    """Only observed terminal, successful scheduled run occupancy; not business success."""
    by_workflow = defaultdict(list)
    seen = set()
    for row in rows:
        rid, workflow = row.get("id"), row.get("workflow_id")
        if (not rid or rid in seen or not workflow or row.get("org_id") != org_id
                or row.get("environment") != environment or row.get("trigger_type") != "schedule"
                or row.get("run_type") != "execute" or row.get("status") != "completed"):
            continue
        start, end = _timestamp(row.get("created_at")), _timestamp(row.get("completed_at"))
        if start is None or end is None or not (now-timedelta(days=30) <= start < end <= now):
            continue
        seen.add(rid)
        by_workflow[str(workflow)].append((end-start).total_seconds())
    estimates = {}
    for wf, values in by_workflow.items():
        ordered = sorted(values)
        enough = len(values) >= MIN_DURATION_SAMPLES
        estimates[wf] = {"sample_count": len(values), "median_seconds": median(values) if enough else None,
                         "p90_seconds": ordered[ceil(.9*len(values))-1] if enough else None}
    return estimates


def load_duration_estimates(client: Any, org_id: str, environment: str, now: datetime) -> dict[str, dict]:
    rows = (client.table("workflow_runs").select("id,org_id,environment,workflow_id,trigger_type,run_type,status,created_at,completed_at")
            .eq("org_id",org_id).eq("environment",environment).eq("trigger_type","schedule").eq("run_type","execute")
            .eq("status","completed").gte("created_at",(now-timedelta(days=30)).isoformat())
            .order("completed_at",desc=True).limit(MAX_HISTORY).execute().data)
    if not isinstance(rows,list):
        raise RuntimeError("Operational history unavailable")
    return duration_estimates(rows,org_id=org_id,environment=environment,now=now)


def scheduled_fires(schedule: dict, now: datetime, end: datetime) -> int | None:
    """Nominal future fires plus one coalesced overdue window, not promised dispatches."""
    if schedule.get("enabled") is not True:
        return 0
    next_at = _timestamp(schedule.get("next_run_at"))
    if next_at is None:
        return None
    if next_at >= end:
        return 0
    if is_once_schedule(schedule_type=schedule.get("schedule_type"),cron_expression=schedule.get("cron_expression")):
        return 1
    # Use the exact existing calendar implementation; ensure an overdue window
    # counts once and never expand historical missed intervals.
    try:
        CronTrigger.from_crontab(normalize_cron_expression(schedule.get("cron_expression") or ""), timezone=resolve_timezone(schedule.get("timezone")))
    except (ValueError, TypeError, AttributeError):
        return None
    start=max(next_at,now)
    if next_at<=now:
        start=now+timedelta(microseconds=1)
    occurrences=expand_cron_occurrences(str(schedule.get("cron_expression") or ""),start,end,
        max_occurrences=MAX_CALENDAR_OCCURRENCES,tz_name=schedule.get("timezone"),ends_at=schedule.get("ends_at"),
        schedule_type=schedule.get("schedule_type"),run_at=schedule.get("run_at"))
    if len(occurrences) >= MAX_CALENDAR_OCCURRENCES:
        return None  # bounded expansion: do not report a truncated count as total
    # A stored future window must appear in the calendar; mismatches are unknown,
    # not zero demand. Old due windows remain one even when the recurrence ended.
    if next_at>now and (not occurrences or _timestamp(occurrences[0])!=next_at):
        return None
    return int(next_at<=now)+len(occurrences)


def _policy(client: Any, org_id: str) -> dict:
    rows=client.table("organizations").select("settings").eq("id",org_id).limit(2).execute().data
    if not isinstance(rows,list) or len(rows)!=1 or not isinstance(rows[0].get("settings"),dict):
        raise RuntimeError("Organization policy unavailable")
    enterprise=rows[0]["settings"].get("enterprise",{})
    if not isinstance(enterprise,dict):
        raise RuntimeError("Enterprise policy unavailable")
    return enterprise


def scheduler_priorities(client: Any, org_id: str) -> dict[str,int] | None:
    """Opt-in deterministic ordering, never ML grants or policy limit changes."""
    cfg=_policy(client,org_id).get("workflowScheduling")
    if not isinstance(cfg,dict) or cfg.get("adaptiveOrdering") is not True:
        return None
    mapping=cfg.get("schedulePriorities",{})
    if not isinstance(mapping,dict) or any(type(v) is not int or not 0<=v<=3 for v in mapping.values()):
        return None
    return mapping


def adaptive_order(rows: list[dict], priorities: dict[str,int], estimates: dict[tuple[str,str],dict], now: datetime) -> list[dict]:
    """Age buckets dominate explicit priority; measured short jobs break ties only.

    Missing measurements preserve FIFO within a priority bucket by disabling
    the duration tie-break for that bucket. No row is dropped or delayed by a model.
    """
    groups=defaultdict(list)
    for row in rows:
        at=_timestamp(row.get("next_run_at"))
        if at is None:
            return rows
        age=max(0,int((now-at).total_seconds()//3600))
        groups[(-age,-priorities.get(str(row["id"]),0))].append(row)
    ordered=[]
    for key in sorted(groups):
        items=groups[key]
        def estimate(r):
            value = estimates.get((str(r.get("environment")),str(r.get("workflow_id"))))
            return value if value and _number(value.get("p90_seconds")) is not None else None
        if all(estimate(r) for r in items):
            items=sorted(items,key=lambda r:(estimate(r)["p90_seconds"],_timestamp(r["next_run_at"]),str(r["id"])))
        else:
            items=sorted(items,key=lambda r:(_timestamp(r["next_run_at"]),str(r["id"])))
        ordered.extend(items)
    return ordered


def _pool_projection(client: Any, org_id: str, policy: dict, now: datetime) -> dict:
    cfg=policy.get("autonomousResourcePool")
    if cfg is None:
        return {"status":"not_configured"}
    if not isinstance(cfg,dict):
        return {"status":"unavailable"}
    today=now.date()
    rows=(client.table("organization_autonomous_usage_daily").select("org_id,usage_date,action_count,token_count,spend_usd")
          .eq("org_id",org_id).gte("usage_date",(today-timedelta(days=7)).isoformat()).lte("usage_date",today.isoformat())
          .limit(9).execute().data)
    if not isinstance(rows,list):
        return {"status":"unavailable"}
    dates={}
    valid_days={(today-timedelta(days=i)).isoformat() for i in range(8)}
    for row in rows:
        day=row.get("usage_date")
        if row.get("org_id")!=org_id or day not in valid_days or day in dates:
            return {"status":"unavailable"}
        dates[day]=row
    prior=[dates.get((today-timedelta(days=i)).isoformat()) for i in range(1,8)]
    result={}
    for field,cap_key in (("action_count","maxActionsPerDay"),("token_count","maxTokensPerDay"),("spend_usd","maxSpendUsdPerDay")):
        cap=_number(cfg.get(cap_key)); actual=_number(dates.get(today.isoformat(),{}).get(field))
        raw=[_number(r.get(field)) for r in prior if r is not None]
        recent=sorted(v for v in raw if v is not None)
        enough=len(recent)==7  # absent rows are unknown, never synthesized zero days
        p90=recent[ceil(.9*len(recent))-1] if enough else None
        invalid=cfg.get(cap_key) is not None and cap is None
        result[field]={"limit":cap,"allocated_today":actual,"sample_days":len(recent),
            "typical_day_estimate":median(recent) if enough else None,"historical_p90":p90,
            "remaining_today":max(0,cap-actual) if cap is not None and actual is not None else None,
            "review_pressure":None if invalid or cap is None else ((actual is not None and actual>=cap) or (p90 is not None and p90>cap)) if actual is not None or p90 is not None else None}
    return {"status":"estimated" if all(v["sample_days"]==7 for v in result.values()) else "insufficient_history",
            "scope":"organization_utc_day_reservations_not_invoices","dimensions":result}


def operational_resource_plan(client: Any, org_id: str, environment: str, *, now: datetime | None=None) -> dict:
    now=now or datetime.now(timezone.utc)
    end=now+timedelta(hours=24)
    policy=_policy(client,org_id)
    rows=(client.table("workflow_schedules").select("*").eq("org_id",org_id).eq("environment",environment)
          .eq("enabled",True).order("next_run_at").limit(MAX_SCHEDULES+1).execute().data)
    if not isinstance(rows,list):
        raise RuntimeError("Schedules unavailable")
    truncated=len(rows)>MAX_SCHEDULES
    estimates=load_duration_estimates(client,org_id,environment,now)
    demand=[]
    for row in rows[:MAX_SCHEDULES]:
        if row.get("org_id")!=org_id or row.get("environment")!=environment:
            raise RuntimeError("Schedule scope mismatch")
        fires=scheduled_fires(row,now,end)
        est=estimates.get(str(row.get("workflow_id")))
        demand.append({"schedule_id":row["id"],"workflow_id":row.get("workflow_id"),"nominal_fires":fires,
            "sample_count":est["sample_count"] if est else 0,
            "estimated_slot_hours":0 if fires==0 else round(fires*est["median_seconds"]/3600,3) if fires is not None and est and est["median_seconds"] is not None else None,
            "historical_p90_slot_hours":0 if fires==0 else round(fires*est["p90_seconds"]/3600,3) if fires is not None and est and est["p90_seconds"] is not None else None})
    coverage=not truncated and all(d["nominal_fires"] is not None and (d["nominal_fires"]==0 or d["estimated_slot_hours"] is not None) for d in demand)
    total=sum(d["estimated_slot_hours"] or 0 for d in demand) if coverage else None
    cfg=policy.get("workflowScheduling")
    cap=_number(cfg.get("maxActiveScheduledRuns")) if isinstance(cfg,dict) else None
    active=(client.table("workflow_runs").select("id",count="exact",head=True).eq("org_id",org_id)
            .eq("trigger_type","schedule").eq("run_type","execute").in_("status",list(ACTIVE_STATES)).execute().count)
    if type(active) is not int or active<0:
        active=None
    try:
        pool=_pool_projection(client,org_id,policy,now)
    except Exception:
        pool={"status":"unavailable"}
    recommendations = []
    if cap is not None and active is not None and active >= cap:
        recommendations.append({"type":"active_capacity_saturated","action":"Review active or approval-waiting scheduled runs before adding more load.",
                                "evidence":{"active_scheduled_runs":active,"configured_limit":cap},"advisory_only":True})
    if cap is not None and total is not None and total > cap*24:
        recommendations.append({"type":"environment_demand_pressure","action":"Review staggered schedule windows or approved capacity allocation; do not bypass limits.",
                                "evidence":{"estimated_slot_hours":round(total,3),"organization_capacity_slot_hours":cap*24},"advisory_only":True})
    if not coverage:
        recommendations.append({"type":"incomplete_demand_evidence","action":"Collect more measured run history or inspect incomplete calendar coverage before changing capacity.",
                                "evidence":{"missing_duration_or_calendar":sum(d["nominal_fires"] is None or (d["nominal_fires"]>0 and d["estimated_slot_hours"] is None) for d in demand),"truncated":truncated},"advisory_only":True})
    for dimension, item in pool.get("dimensions",{}).items():
        if item.get("review_pressure") is True:
            recommendations.append({"type":"resource_pool_pressure","action":"Review the constrained autonomous resource allocation and defer nonessential workload within approved limits.",
                                    "evidence":{"dimension":dimension,"limit":item["limit"],"allocated_today":item["allocated_today"],"historical_p90":item["historical_p90"]},"advisory_only":True})
    return {"status":"estimated" if coverage else "partial", "advisory_only":True,"as_of":now.isoformat(),"horizon_end":end.isoformat(),
        "environment":environment,"demand":demand,"demand_truncated":truncated,"estimated_slot_hours":round(total,3) if total is not None else None,
        "nominal_fires":sum(d["nominal_fires"] for d in demand) if not truncated and all(d["nominal_fires"] is not None for d in demand) else None,
        "capacity":{"scope":"all_organization_environments","configured_active_limit":cap,"active_scheduled_runs":active,
                    "remaining_active_slots":max(0,cap-active) if cap is not None and active is not None else None,
                    "review_pressure":(active>=cap or (total is not None and total>cap*24)) if cap is not None and active is not None else None},
        "resource_pool":pool,"recommendations":recommendations,"method":"nominal_calendar_and_measured_successful_run_occupancy",
        "limitations":"Calendar is not guaranteed dispatch; completed-run duration includes possible approval waits and excludes failed or unresolved runs. Historical p90 is not a prediction interval. Capacity is shared across environments; this demand view is one environment."}
