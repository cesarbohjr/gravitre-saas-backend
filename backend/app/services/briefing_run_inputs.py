"""What a Play needs to run, taken from the business briefing that offered it.

Only which briefing is meant comes with the request. The campaigns and the amount are read from the saved
briefing itself, so nobody can start the option with other values than the ones it was offered with. Every run of
such a Play, whatever starts it, goes through ``refuse_without_briefing``.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from fastapi import HTTPException

from app.services.business_assessment import WINDOW_DAYS, without_removed_apps
from app.services.business_assessment_reads import NO_CENTS, apps_in_use, moment

logger = logging.getLogger(__name__)
MOVE_BUDGET = "marketing_to_sales_move_budget"
MAX_AGE = timedelta(days=7)
# As long as the move's result is counted over (crm-campaign-opportunities in the growth pack).
MEASURED_OVER = timedelta(days=28)
_ACTIONS = {"googleads.campaigns.update_budget_split", "google_ads.campaigns.update_budget_split"}
_STALE = "This is no longer what your latest briefing suggests. Refresh the briefing and start from there."

ALREADY_STARTED = "This was already started from this briefing. Refresh the briefing to see what it suggests now."


class BriefingOptionUnavailable(ValueError):
    """The briefing doesn't offer this any more, in words for the person who asked."""


class AppsUnread(RuntimeError):
    """Which apps are connected couldn't be read, so nothing may be concluded from a briefing about them."""


def needs_briefing(play_key: str) -> bool:
    return play_key == MOVE_BUDGET


def start_id(org_id: str, briefing_id: Any, play_key: str) -> str:
    """One briefing starts its option once, however often or from wherever it's asked."""
    return str(uuid5(NAMESPACE_URL, f"gravitre:briefing-option:{org_id}:{briefing_id}:{play_key}"))


def started_from(client: Any, org_id: str, briefing_id: Any, play_key: str) -> bool:
    """Whether this briefing's option was started. A start that failed before anything was made can be tried again."""
    rows = (client.table("play_runs").select("status,workflow_run_ids").eq("org_id", org_id).eq("id", start_id(org_id, briefing_id, play_key)).limit(1).execute().data or [])
    return any(r.get("status") != "failed" or r.get("workflow_run_ids") for r in rows)


def take_failed_start(client: Any, org_id: str, row: dict[str, Any]) -> bool:
    """Starts again what failed before a run was made. Of two at once, the database lets one through."""
    again = {k: v for k, v in row.items() if k not in ("id", "org_id")}
    return bool(client.table("play_runs").update(again).eq("id", row["id"]).eq("org_id", org_id).eq("status", "failed").eq("workflow_run_ids", "{}").execute().data)


def refuse_without_briefing(client: Any, org_id: str, workflow_id: str, definition: Any, parameters: Any) -> None:
    """For every new run that doesn't come from a briefing: a button, the API, a schedule, an event or a repeat of an older run."""
    named = (parameters or {}).get("play") if isinstance(parameters, dict) else None
    ours = isinstance(named, dict) and needs_briefing(str(named.get("key")))
    steps = definition.get("steps") if isinstance(definition, dict) else None
    if not ours and any(isinstance(s, dict) and (s.get("config") or {}).get("action") in _ACTIONS for s in steps or []):
        from app.plays.workflow_bindings import stored_play_binding

        # As saved with the workflow: what the request calls it, or leaves out, doesn't decide.
        bound = stored_play_binding(client, org_id, workflow_id)
        ours = bound is not None and needs_briefing(str(bound.get("key")))
    if ours:
        raise HTTPException(status_code=422, detail="This Play starts only from the business briefing that suggests it.")


def briefing_run_inputs(client: Any, org_id: str, briefing_id: str | None, play_key: str, *, now: datetime | None = None) -> dict[str, Any]:
    """The option's own values as run inputs. Only the newest finished briefing counts, and only while it's fresh."""
    if not briefing_id:
        raise BriefingOptionUnavailable("Start this from the business briefing that suggests it.")
    from app.services.recommendation_heuristics_service import load_connected_connectors

    unread: list[str] = []
    connections = load_connected_connectors(client, org_id, unread)
    if unread:
        raise AppsUnread("Your connected apps couldn't be checked. Nothing was started. Try again.")
    rows = (
        client.table("intelligence_overview_sweeps").select("id,status,results").eq("org_id", org_id)
        .in_("status", ["completed", "partial"]).order("created_at", desc=True).limit(5).execute().data or []
    )
    newest = next((r for r in rows if (r.get("results") or {}).get("briefing")), None)
    if newest is None or str(newest["id"]) != str(briefing_id):
        raise BriefingOptionUnavailable(_STALE)
    briefing = without_removed_apps(newest["results"]["briefing"], apps_in_use(connections))
    made, block = moment(briefing.get("generated_at")), briefing.get("marketing_to_sales") or {}
    option = next((o for o in block.get("options") or [] if o.get("play_key") == play_key and o.get("kind") == block.get("first")), None)
    if option is None or not option.get("moves") or made is None or made < (now or datetime.now(UTC)) - MAX_AGE:
        raise BriefingOptionUnavailable(_STALE)
    (move,) = option["moves"]
    # The briefing speaks of its whole period, an ad budget of one day. Never more than was offered.
    daily = (Decimal(str(move["amount"])) / WINDOW_DAYS).quantize(Decimal(1 if move.get("currency") in NO_CENTS else "0.01"), rounding=ROUND_DOWN)
    if daily <= 0:
        raise BriefingOptionUnavailable("The suggested amount is too small to move.")
    inputs = {"FROM_CAMPAIGN_ID": str(move["from"]), "TO_CAMPAIGN_ID": str(move["to"]), "DAILY_AMOUNT": float(daily)}
    _refuse_while_unmeasured(client, org_id, play_key, {inputs["FROM_CAMPAIGN_ID"], inputs["TO_CAMPAIGN_ID"]}, now or datetime.now(UTC))
    return inputs


def with_ways_to_start(client: Any, org_id: str, briefing: dict[str, Any]) -> dict[str, Any]:
    """A saved briefing with, on what suggests a move, where it can be asked for: this workspace's own Play, the listing it
    can be installed from, or why not now. Left out when there is neither, and when it can't be told: the goal is still there."""
    if not any((r.get("goal") or {}).get("play") for r in briefing.get("recommendations") or []):
        return briefing
    option = next((o for o in (briefing.get("marketing_to_sales") or {}).get("options") or [] if o.get("play_key") == MOVE_BUDGET), None)
    try:
        start = _way_to_start(client, org_id, option, briefing)
    except Exception:  # noqa: BLE001 - a briefing is shown whether or not this is known
        logger.warning("briefing_way_to_start_unread org_id=%s", org_id, exc_info=True)
        start = None
    if start is None:
        return briefing
    return {**briefing, "recommendations": [{**r, "start": start} if (r.get("goal") or {}).get("play") == MOVE_BUDGET else r for r in briefing["recommendations"]]}


def _way_to_start(client: Any, org_id: str, option: dict[str, Any] | None, briefing: dict[str, Any]) -> dict[str, str] | None:
    if option is None or not option.get("moves"):
        return None
    installed = (client.table("play_installations").select("id").eq("org_id", org_id).eq("environment_name", "production")
                 .eq("play_key", MOVE_BUDGET).in_("status", ["draft", "ready", "active"]).limit(1).execute().data or [])
    if not installed:
        slug = f"growth-pipeline-play-{MOVE_BUDGET}"
        listed = (client.table("marketplace_assets").select("slug").eq("slug", slug).eq("status", "published").eq("visibility", "public").limit(1).execute().data or [])
        return {"listing": slug} if listed else None
    (move,) = option["moves"]
    now, made = datetime.now(UTC), moment(briefing.get("generated_at"))
    if made is None or made < now - MAX_AGE:
        return {"waiting": "This briefing is over a week old. Refresh it to see what it suggests now."}
    try:
        _refuse_while_unmeasured(client, org_id, MOVE_BUDGET, {str(move["from"]), str(move["to"])}, now)
    except BriefingOptionUnavailable as exc:
        return {"waiting": str(exc)}
    if started_from(client, org_id, briefing.get("sweep_id"), MOVE_BUDGET):
        return {"waiting": ALREADY_STARTED}
    return {"play": MOVE_BUDGET}


def _refuse_while_unmeasured(client: Any, org_id: str, play_key: str, campaigns: set[str], now: datetime) -> None:
    """One move at a time, and not of campaigns whose last move can't be counted yet: a second would hide what the first one did.
    Counted from when a run ended, not from when it was asked for: it may have waited weeks for its approval."""
    earlier = (client.table("workflow_runs").select("status,parameters,completed_at").eq("org_id", org_id)
               .eq("parameters->play->>key", play_key).order("created_at", desc=True).limit(100).execute().data or [])
    for run in earlier:
        if run.get("status") in ("failed", "cancelled"):
            continue
        done = moment(run.get("completed_at"))
        if done is None or run.get("status") in ("pending_approval", "awaiting_approval", "running", "verifying", "paused"):
            waits = run.get("status") in ("pending_approval", "awaiting_approval")
            raise BriefingOptionUnavailable(f"Another budget move {'is already waiting for approval' if waits else 'has not finished yet'}.")
        moved = run.get("parameters") or {}
        if done > now - MEASURED_OVER and campaigns & {moved.get("FROM_CAMPAIGN_ID"), moved.get("TO_CAMPAIGN_ID")}:
            raise BriefingOptionUnavailable(f"Budget was already moved for one of these campaigns on {_day(done)}. Its result can be counted from {_day(done + MEASURED_OVER)}; another move now would hide it.")


def _day(when: datetime) -> str:
    return f"{when:%B} {when.day}"
