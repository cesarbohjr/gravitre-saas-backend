"""Durable tenant-isolated, read-only intelligence sweep worker.

It looks at how the connected apps are used, then reads their records through governed reads and writes the
business briefing (``business_assessment``). What couldn't be read is named. Nothing is written to an app.
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
import os
from time import monotonic
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from app.config import Settings, get_settings
from app.core.logging import get_logger
from app.services.recommendation_heuristics_service import (
    build_heuristic_recommendations, load_connected_connectors, load_installed_packs, load_usage_by_connector,
)
from app.workflows.repository import get_supabase_client

logger = get_logger(__name__)

MAX_SWEEPS_PER_TICK = 5
MAX_RECOMMENDATIONS = 20


def _sweep_utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def sync_supported_knowledge_sources(client: Any, settings: Settings, org_id: str) -> list[dict[str, Any]]:
    """Reuse governed ingestion for specifically supported, authorized provider types.

    Off unless explicitly enabled, bounded to three connectors per sweep.
    This synchronizes provider knowledge, *not* universal business data.
    """
    if os.getenv("INTELLIGENCE_OVERVIEW_KNOWLEDGE_SYNC_ENABLED", "").lower() not in {"1", "true"}:
        return []
    from app.services.knowledge_sync_service import (
        SOURCE_REGISTRY, trigger_connector_knowledge_sync, connector_is_due,
    )

    rows = (client.table("connectors")
            .select("id,org_id,type,vendor,status,config,environment,sync_frequency,last_sync_at")
            .eq("org_id", org_id).eq("status", "active")
            .in_("type", list(SOURCE_REGISTRY))
            .is_("deleted_at", "null").limit(3).execute())
    output = []
    for connector in list(rows.data or []):
        vendor = str(connector.get("type") or "")
        if not connector_is_due(connector):
            output.append({"vendor": vendor, "status": "not_due"})
            continue
        try:
            receipt = trigger_connector_knowledge_sync(
                client, settings, org_id, str(connector["id"]),
                actor_id="system", trigger_type="manual", full_sync=True,
            )
            output.append({"vendor": vendor,
                           "status": str(receipt.get("status") or "submitted"),
                           "connector_id": str(connector["id"])})
        except Exception:
            # Do not leak tokens/provider payloads/errors into assessment results.
            output.append({"vendor": vendor, "status": "sync_unavailable"})
    return output


def assessment_for_org(client: Any, org_id: str) -> dict[str, Any]:
    """Never infer account value or causality from a connector's presence."""
    unread: list[str] = []
    connected = load_connected_connectors(client, org_id, unread)
    if unread:
        raise RuntimeError("connected apps could not be read")  # The sweep failed. It didn't find none.
    usable = [c for c in connected if c.get("executable")]
    vendors = sorted({str(c["vendor"]) for c in usable})
    usage = load_usage_by_connector(client, org_id, unavailable=unread)
    advisory = build_heuristic_recommendations(
        connected_connectors=connected,
        usage_by_connector=usage,
        installed_packs=load_installed_packs(client, org_id, unread),
        unavailable=unread,
    )
    findings = []
    for item in usable:
        vendor = str(item["vendor"])
        invocations = usage.get(vendor)
        if invocations is None:
            continue
        findings.append({
            "id": "usage:" + vendor,
            "kind": "connector_usage",
            "title": vendor + " activity measured",
            "description": f"{invocations} recorded tool invocations over the telemetry window.",
            "sources": [{"kind": "audit_events", "vendor": vendor}],
            "confidence": None,
            "confidence_source": "measured_usage_telemetry",
            "lookback_days": 30,
            "business_impact": None,
            "advisory_only": True,
        })
    return {
        "analysis_type": "integration_telemetry_only",
        "coverage_verified": False,
        "comprehensive": False,
        "connectors": vendors,
        "insights": findings[:MAX_RECOMMENDATIONS],
        "recommendations": list(advisory.get("recommendations") or [])[:MAX_RECOMMENDATIONS],
        "outcomes": [],
        "actions": [],
        "limitations": [
            "Historical provider backfill not performed by this worker.",
            "Cross-department business facts, causation, and monetary impact not inferred.",
            "Usage telemetry does not prove that every provider data scope is authorized.",
            *(f"Couldn't read {name}." for name in unread),
        ],
        "generated_at": _sweep_utc_timestamp(),
        "advisory_only": True,
    }


def briefing_for_org(client: Any, settings: Settings, org_id: str, sweep_id: str, *, started: float | None = None) -> dict[str, Any]:
    """The briefing from the apps' own records. Progress is saved as each app is read, so the page shows what is happening."""
    from app.services.business_assessment import assess
    from app.services.business_assessment_reads import read_business

    def on_read(done: int, apps: list[dict[str, str]]) -> None:
        now = {"reading": apps[done]["label"], "done": done, "total": len(apps), "apps": apps}
        try:
            (client.table("intelligence_overview_sweeps").update({"results": {"progress": now}})
             .eq("org_id", org_id).eq("id", sweep_id).eq("status", "running").execute())
        except Exception:
            pass  # Only the progress line is lost.

    unread: list[str] = []
    connected = load_connected_connectors(client, org_id, unread)
    if unread:
        raise RuntimeError("connected apps could not be read")
    now = datetime.now(timezone.utc)
    readings, not_supported = read_business(client, org_id, connected, settings, now=now, on_read=on_read, started=started)
    try:
        compared = _campaigns_and_sales(settings, org_id, readings, now)
    except Exception as exc:  # noqa: BLE001 — comparing campaigns with sales must not cost the rest of the briefing.
        logger.warning("campaign comparison failed error=%s", type(exc).__name__)
        compared = _uncompared()
    renewals = _renewals(client, settings, org_id, readings, connected, now)
    deliveries = _deliveries(client, settings, org_id, readings, now)
    _count_goals(client, org_id, readings, now)
    try:
        return assess(readings, now=now, not_supported=not_supported, compared=compared, renewals=renewals, deliveries=deliveries)
    except Exception as exc:  # noqa: BLE001 — nor must showing any of them.
        logger.warning("briefing parts failed error=%s", type(exc).__name__)
    return assess(readings, now=now, not_supported=not_supported, compared=compared and _uncompared(), renewals=renewals and _not_worked_out(),
                  deliveries=deliveries and _deliveries_unknown())


def _count_goals(client: Any, org_id: str, readings: list[Any], now: datetime) -> None:
    """Goals made from an earlier briefing, counted again. When that fails, what was counted before still stands."""
    from app.services.briefing_goals import count_goals

    try:
        count_goals(client, org_id, readings, now)
    except Exception as exc:  # noqa: BLE001 — neither must this.
        logger.warning("goal count failed error=%s", type(exc).__name__)


def _uncompared() -> dict[str, Any]:
    from app.services.marketing_to_sales import stopped

    return stopped("Your campaigns and sales records couldn't be compared this time.")


def _not_worked_out() -> dict[str, Any]:
    from app.services.renewals import stopped

    return stopped(["Your customers' renewals couldn't be worked out this time."])


def _campaigns_and_sales(settings: Settings, org_id: str, readings: list[Any], now: datetime) -> dict[str, Any] | None:
    """Ads and CRM records read together, where the workspace has both."""
    from app.ml.bound_training_data import collect_bound_records
    from app.ml.training_consent import training_is_approved
    from app.services.marketing_to_sales import LOSS, investigate_marketing_to_sales
    from app.services.recommendation_quality_engine import RecommendationQualityEngine

    if {"ads", "deals"} - {r.kind for r in readings}:
        return None

    async def compare() -> dict[str, Any]:
        approved, closed = await training_is_approved(org_id, LOSS, settings), []
        for row in collect_bound_records(org_id, LOSS, settings) if approved else []:
            told = json.loads(row["input"])
            closed.append({**{k: told.get(k) for k in ("entity_id", "observed_at", "outcome_observed_at")}, "features": told.get("features") or {},
                           "lost": int(row["expected_output"]), "label_source": "human_reviewed"})
        # No app or setting here says what spend was approved, or keeps weekly revenue for long enough, so neither is made up.
        return await investigate_marketing_to_sales(readings, now=now, org_id=org_id, approved_spend=None, deal_history=closed, training_approved=approved,
                                                    revenue_history=[], ranker=RecommendationQualityEngine(settings))

    return asyncio.run(compare())


def _company_finder(client: Any, settings: Settings, org_id: str, connected: list[dict[str, Any]]) -> Callable[[str], dict[str, Any] | None] | None:
    """Which one company in HubSpot has a web address, and whether someone looks after it. None without exactly one HubSpot account to ask."""
    from app.services.business_assessment_reads import ACTOR, in_use
    from app.services.sealed_read_execution import invoke_compiled_read
    from app.services.tool_types import ToolContext

    ours = [c for c in connected if c["vendor"] == "hubspot" and in_use(c)]
    if len(ours) != 1 or not ours[0].get("executable"):
        return None
    link = str(ours[0]["id"])
    ctx = ToolContext(settings=settings, client=client, org_id=org_id, actor_id=ACTOR, environment_name="production", connector_id=link)

    def find(domain: str) -> dict[str, Any] | None:
        try:
            got = invoke_compiled_read(ctx, "hubspot.companies.search", {
                "connector_id": link, "limit": 2, "properties": ["name", "domain", "hubspot_owner_id"],
                "filter_groups": [{"filters": [{"propertyName": "domain", "operator": "EQ", "value": domain}]}]})
        except Exception as exc:  # noqa: BLE001 — who is due doesn't depend on this.
            logger.warning("company lookup failed error=%s", type(exc).__name__)
            raise LookupError("HubSpot couldn't be read") from None
        rows = (got.data or {}).get("results") if got.success else None
        if not isinstance(rows, list):
            raise LookupError("HubSpot couldn't be read")
        if len(rows) != 1 or not rows[0].get("id"):
            return None  # None, or two: which one is meant can't be told.
        told = rows[0].get("properties") or {}
        return {"id": str(rows[0]["id"]), "connector": link, "name": told.get("name"), "owner": bool(told.get("hubspot_owner_id"))}

    return find


def _renewals(client: Any, settings: Settings, org_id: str, readings: list[Any], connected: list[dict[str, Any]], now: datetime) -> dict[str, Any] | None:
    """Who is due to renew, and how the customers an earlier briefing listed turned out."""
    from app.services.recommendation_quality_engine import RecommendationQualityEngine
    from app.services.renewals import DUE_DAYS, SETTLED_DAYS, investigate_renewals, last_list

    if all(r.kind != "subscriptions" for r in readings):
        return None
    try:
        rows = _kept_lists(client, org_id, "renewals", now, DUE_DAYS + SETTLED_DAYS + 45)
        return asyncio.run(investigate_renewals(readings, now=now, org_id=org_id, connected={str(c["vendor"]) for c in connected if c.get("executable")}, ranker=RecommendationQualityEngine(settings),
                                               earlier=last_list(rows, now), find_company=_company_finder(client, settings, org_id, connected)))
    except Exception as exc:  # noqa: BLE001 — neither must this.
        logger.warning("renewals failed error=%s", type(exc).__name__)
        return _not_worked_out()


def _kept_lists(client: Any, org_id: str, part: str, now: datetime, days: int) -> list[dict[str, Any]]:
    """What this workspace's own briefings kept of one part, newest first."""
    return (client.table("intelligence_overview_sweeps").select(f"created_at,{part}:results->briefing->{part}").eq("org_id", org_id).in_("status", ["completed", "partial"])
            .gte("created_at", (now - timedelta(days=days)).isoformat()).lte("created_at", now.isoformat()).order("created_at", desc=True).limit(100).execute().data or [])


def _deliveries_unknown() -> dict[str, Any]:
    from app.services.late_deliveries import stopped

    return stopped(["Your promised orders couldn't be worked out this time."])


def _deliveries(client: Any, settings: Settings, org_id: str, readings: list[Any], now: datetime) -> dict[str, Any] | None:
    """Which promised orders are late or may be, and how those an earlier briefing listed turned out."""
    from app.services.late_deliveries import KNOWN_DAYS, first_listed, investigate_deliveries
    from app.services.recommendation_quality_engine import RecommendationQualityEngine

    if all(r.kind != "orders" for r in readings):
        return None
    try:
        rows = _kept_lists(client, org_id, "deliveries", now, KNOWN_DAYS)
        earlier, first = first_listed(rows, now)
        return investigate_deliveries(readings, now=now, earlier=earlier, first=first,
                                      rank=lambda some: asyncio.run(RecommendationQualityEngine(settings).rank_recommendations(some, org_id=org_id, proven_only=True)))
    except Exception as exc:  # noqa: BLE001 — nor must this.
        logger.warning("deliveries failed error=%s", type(exc).__name__)
        return _deliveries_unknown()


def _settle_completed_sweep(client: Any, org_id: str, sweep_id: str) -> None:
    """Conservative consumption: completed, partial and attempted failures all count.

    Failed settlement is retried by the recovery batch. No automatic refunds of
    performed provider reads, and no silent unmetered processing.
    """
    from app.billing.intelligence_sweep_meter import settle_sweep
    settle_sweep(client, org_id, sweep_id)


def _tell_who_asked(client: Any, org_id: str, sweep_id: str) -> None:
    """One notice to the person who asked, if they may still see the briefing. It has no customer, amount or quote: it can go to email and Slack."""
    from app.services.notification_emitter import emit_notification
    from app.services.ops_notifications import org_member_user_ids

    rows = (client.table("intelligence_overview_sweeps").select("id,requested_by,status,results,completed_at")
            .eq("org_id", org_id).eq("id", sweep_id).limit(1).execute()).data or []
    row = rows[0] if rows else {}
    user, briefing = str(row.get("requested_by") or ""), (row.get("results") or {}).get("briefing")
    failed, found = row.get("status") == "failed", len((briefing or {}).get("recommendations") or [])
    if not user or not (failed or briefing) or user not in org_member_user_ids(client, org_id, ["owner", "admin"]):
        return
    if failed:
        title, body = "Your business briefing couldn't be finished", "It stopped before the end. Open it to try again."
    elif not (states := [x["state"] for a in briefing["coverage"]["areas"] for x in a["apps"] if x["app"] != "gravitre"]) and not found:  # Gravitre's own runs can still have a finding.
        title, body = "Your business briefing had nothing to read", "No connected app has records it can read yet."
    elif set(states) == {"couldnt_check"} and not found:
        title, body = "Your business briefing couldn't read your apps", "Open it to see what happened."
    else:
        title = "Your business briefing is ready"
        body = f"{found} {'thing' if found == 1 else 'things'} stood out." if found else "Nothing stood out in what was read."
        body += "" if briefing.get("complete") else " Not everything could be read, and it says what."
    emit_notification(client, org_id=org_id, user_id=user, event_type="briefing_ready", title=title, body=body,
                      entity_ref={"entity_type": "business_briefing", "entity_id": sweep_id, "result_url": "/intelligence/briefing"},
                      channel_hints={"bell": True, "email": True, "slack": True}, email_context={"kind": "notice", "cta_label": "Open the briefing"},
                      delivery_id=str(uuid5(NAMESPACE_URL, f"gravitre:briefing:{org_id}:{sweep_id}:{user}")), happened_at=row.get("completed_at"))


def _finish(client: Any, org_id: str, sweep_id: str) -> None:
    """Told first, then settled: a server that stops in between leaves the unit reserved, so the next pass does both. Nobody is told twice."""
    try:
        _tell_who_asked(client, org_id, sweep_id)
    except Exception:
        pass  # The briefing is saved and the count must not wait for a notice.
    _settle_completed_sweep(client, org_id, sweep_id)


def _has_reserved_sweep_unit(client: Any, org_id: str, sweep_id: str) -> bool:
    rows = (client.table("intelligence_sweep_usage_ledger")
            .select("sweep_id,state").eq("org_id", org_id)
            .eq("sweep_id", sweep_id).eq("state", "reserved")
            .limit(1).execute()).data or []
    return bool(rows)


def process_queued_sweep(client: Any, row: dict[str, Any], settings: Settings | None = None) -> dict[str, Any]:
    """Claim with status CAS and enforce explicit tenant constraints on all writes."""
    org_id, sweep_id = str(row["org_id"]), str(row["id"])
    # Never execute work admitted by the deprecated non-metered RPC.
    if not _has_reserved_sweep_unit(client, org_id, sweep_id):
        return {"id": sweep_id, "status": "billing_reservation_missing"}
    claim = (client.table("intelligence_overview_sweeps")
             .update({"status": "running", "started_at": _sweep_utc_timestamp()})
             .eq("org_id", org_id).eq("id", sweep_id)
             .eq("status", "queued").execute())
    if not claim.data:
        return {"id": sweep_id, "status": "already_claimed"}
    started = monotonic()
    try:
        syncs = sync_supported_knowledge_sources(client, settings or get_settings(), org_id) if settings is not None else []
        results = assessment_for_org(client, org_id)
        results["knowledge_syncs"] = syncs
        if settings is not None:
            results["briefing"] = briefing_for_org(client, settings, org_id, sweep_id, started=started)
        status = "completed" if (results.get("briefing") or {}).get("complete") else "partial"
        update = {"status": status, "results": results, "completed_at": _sweep_utc_timestamp()}
        completed = (client.table("intelligence_overview_sweeps").update(update)
         .eq("org_id", org_id).eq("id", sweep_id).eq("status", "running").execute())
        if not completed.data:
            return {"id": sweep_id, "status": "completion_conflict"}
        try:
            _finish(client, org_id, sweep_id)
        except Exception:
            pass  # Keep reserved; recovery reconciles without rerunning work.
        return {"id": sweep_id, "status": status, "analysis_type": "integration_telemetry_only"}
    except Exception:
        # Never log raw provider records or internal exception details.
        (client.table("intelligence_overview_sweeps")
         .update({"status": "failed", "error_code": "assessment_failed", "completed_at": _sweep_utc_timestamp()})
         .eq("org_id", org_id).eq("id", sweep_id).eq("status", "running").execute())
        try:
            _finish(client, org_id, sweep_id)
        except Exception:
            pass  # Durable reserved unit is reconciled on a later recovery tick.
        return {"id": sweep_id, "status": "failed"}


def recover_stale_sweeps(client: Any, *, max_age_minutes: int = 30) -> int:
    """Fail interrupted claims so a crashed worker never leaves an endless spinner.

    A retry is a new, explicitly-requested run; no hidden repeated provider reads.
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=max_age_minutes)).isoformat()
    rows = (client.table("intelligence_overview_sweeps")
            .select("id,org_id,status,started_at")
            .eq("status", "running").lt("started_at", cutoff)
            .limit(MAX_SWEEPS_PER_TICK).execute())
    recovered = 0
    for row in list(rows.data or []):
        result = (client.table("intelligence_overview_sweeps")
                  .update({"status": "failed", "error_code": "worker_interrupted",
                           "completed_at": _sweep_utc_timestamp()})
                  .eq("org_id", str(row["org_id"])).eq("id", str(row["id"]))
                  .eq("status", "running").execute())
        if result.data:
            try:
                _finish(client, str(row["org_id"]), str(row["id"]))
            except Exception:
                pass  # Pending ledger remains reserved, never over-admits.
        recovered += bool(result.data)
    return recovered


def reconcile_unsettled_sweep_usage(client: Any, limit: int = 100) -> int:
    """Retry idempotent ledger settlement after a worker/process crash."""
    rows = (client.table("intelligence_sweep_usage_ledger")
            .select("org_id,sweep_id,state")
            .eq("state", "reserved").limit(max(1, min(limit, 100))).execute()).data or []
    settled = 0
    for ledger in rows:
        org_id, sweep_id = str(ledger["org_id"]), str(ledger["sweep_id"])
        sweep = (client.table("intelligence_overview_sweeps")
                 .select("id,status").eq("org_id", org_id).eq("id", sweep_id)
                 .limit(1).execute()).data or []
        if sweep and sweep[0]["status"] in {"partial", "completed", "failed"}:
            try:
                _finish(client, org_id, sweep_id)
                settled += 1
            except Exception:
                continue
    return settled


def process_sweep_batch(settings: Settings | None = None) -> list[dict[str, Any]]:
    client = get_supabase_client(settings or get_settings())
    recover_stale_sweeps(client)
    reconcile_unsettled_sweep_usage(client)
    rows = (client.table("intelligence_overview_sweeps")
            .select("id,org_id,status,created_at")
            .eq("status", "queued").order("created_at").limit(MAX_SWEEPS_PER_TICK).execute())
    return [process_queued_sweep(client, row, settings or get_settings()) for row in list(rows.data or [])]


async def _loop(settings: Settings) -> None:
    while True:
        try:
            await asyncio.to_thread(process_sweep_batch, settings)
        except Exception:
            # Database unavailable: no fake success, next poll will retry.
            pass
        await asyncio.sleep(60)


def start_overview_sweep_worker() -> asyncio.Task | None:
    # Explicitly opt-in only after migration and controlled acceptance tests.
    if os.getenv("INTELLIGENCE_OVERVIEW_SWEEP_WORKER_ENABLED", "").lower() not in {"1", "true"}:
        return None
    return asyncio.create_task(_loop(get_settings()))


async def stop_overview_sweep_worker(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
