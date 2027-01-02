"""What a Play needs to run, taken from the business briefing that offered it.

Only which briefing is meant, and which of the customers or orders it lists, comes with the request. Everything else is read from the
saved briefing itself, so nobody can start the option with other values than the ones it was offered with. Every run of
such a Play, whatever starts it, goes through ``refuse_without_briefing``.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from html import escape
from typing import Any, Callable
from uuid import NAMESPACE_URL, uuid5

from fastapi import HTTPException

from app.services.business_assessment import WINDOW_DAYS, money, without_removed_apps
from app.services.business_assessment_reads import NO_CENTS, apps_in_use, moment
from app.services.late_deliveries import PLAN_PLAY
from app.services.renewals import FOLLOW_UP_PLAY, NO_CHANGE

logger = logging.getLogger(__name__)
MOVE_BUDGET = "marketing_to_sales_move_budget"
MAX_AGE = timedelta(days=7)
# As long as the move's result is counted over (crm-campaign-opportunities in the growth pack).
MEASURED_OVER = timedelta(days=28)
_ACTIONS = {"googleads.campaigns.update_budget_split", "google_ads.campaigns.update_budget_split", "hubspot.tasks.create", "odoo.deliveries.plan_earlier"}
_WAITING = ("pending_approval", "awaiting_approval")
# A day at least, so whoever gets the task has time for it.
SOONEST, BEFOREHAND = timedelta(days=1), timedelta(days=7)
_WHY = {"leaving": "It's already set to end.", "unpaid": "It has an overdue invoice or a failed payment.", "waiting": "They have had a support ticket open for over a week."}
_STALE = "This is no longer what your latest briefing suggests. Refresh the briefing and start from there."

ALREADY_STARTED = "This was already started from this briefing. Refresh the briefing to see what it suggests now."


class BriefingOptionUnavailable(ValueError):
    """The briefing doesn't offer this any more, in words for the person who asked."""


class AppsUnread(RuntimeError):
    """Which apps are connected couldn't be read, so nothing may be concluded from a briefing about them."""


def needs_briefing(play_key: str) -> bool:
    return play_key in (MOVE_BUDGET, FOLLOW_UP_PLAY, PLAN_PLAY)


def start_id(org_id: str, briefing_id: Any, play_key: str, item: str | None = None) -> str:
    """One briefing starts its option once, however often or from wherever it's asked. With customers or orders to choose from, once for each."""
    return str(uuid5(NAMESPACE_URL, f"gravitre:briefing-option:{org_id}:{briefing_id}:{play_key}{':' + item if item else ''}"))


def started_from(client: Any, org_id: str, briefing_id: Any, play_key: str, item: str | None = None) -> bool:
    """Whether this briefing's option was started. A start that failed before anything was made can be tried again."""
    rows = (client.table("play_runs").select("status,workflow_run_ids").eq("org_id", org_id).eq("id", start_id(org_id, briefing_id, play_key, item)).limit(1).execute().data or [])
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
    if not ours and any(isinstance(s, dict) and str((s.get("config") or {}).get("action")).strip().lower() in _ACTIONS for s in steps or []):
        from app.plays.workflow_bindings import stored_play_binding

        # As saved with the workflow: what the request calls it, or leaves out, doesn't decide.
        bound = stored_play_binding(client, org_id, workflow_id)
        ours = bound is not None and needs_briefing(str(bound.get("key")))
    if ours:
        raise HTTPException(status_code=422, detail="This Play starts only from the business briefing that suggests it.")


def briefing_run_inputs(client: Any, org_id: str, briefing_id: str | None, play_key: str, *, item: str | None = None, now: datetime | None = None) -> dict[str, Any]:
    """The option's own values as run inputs. Only the newest finished briefing counts, and only while it's fresh.
    ``item`` is the plan or order, of those the briefing lists, that the option is meant for."""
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
    now = now or datetime.now(UTC)
    made, block = moment(briefing.get("generated_at")), briefing.get("marketing_to_sales") or {}
    if made is None or made < now - MAX_AGE:
        raise BriefingOptionUnavailable(_STALE)
    if play_key == FOLLOW_UP_PLAY:
        found = next((d for d in _to_follow_up(briefing) if d["plans"][0]["id"] == item), None)
        if found is None:
            raise BriefingOptionUnavailable(_STALE)
        if why := _why_not_follow_up(client, org_id, _runs_of(client, org_id, play_key), found, now):
            raise BriefingOptionUnavailable(why)
        return _follow_up_inputs(found, made, now)
    if play_key == PLAN_PLAY:
        order = next((d for d in _to_bring_forward(briefing) if _order_item(d) == item), None)
        if order is None:
            raise BriefingOptionUnavailable(_STALE)
        if why := _why_not_bring_forward(client, org_id, _runs_of(client, org_id, play_key), order, now):
            raise BriefingOptionUnavailable(why)
        return _plan_inputs(order)
    option = next((o for o in block.get("options") or [] if o.get("play_key") == play_key and o.get("kind") == block.get("first")), None)
    if option is None or not option.get("moves"):
        raise BriefingOptionUnavailable(_STALE)
    (move,) = option["moves"]
    # The briefing speaks of its whole period, an ad budget of one day. Never more than was offered.
    daily = (Decimal(str(move["amount"])) / WINDOW_DAYS).quantize(Decimal(1 if move.get("currency") in NO_CENTS else "0.01"), rounding=ROUND_DOWN)
    if daily <= 0:
        raise BriefingOptionUnavailable("The suggested amount is too small to move.")
    inputs = {"FROM_CAMPAIGN_ID": str(move["from"]), "TO_CAMPAIGN_ID": str(move["to"]), "DAILY_AMOUNT": float(daily)}
    _refuse_while_unmeasured(client, org_id, play_key, {inputs["FROM_CAMPAIGN_ID"], inputs["TO_CAMPAIGN_ID"]}, now)
    return inputs


def _to_follow_up(briefing: dict[str, Any]) -> list[dict[str, Any]]:
    """Customers the briefing says need a look, soonest first, unless it puts doing nothing first. Something
    else put first that can't be started from here doesn't take this away. Only those with one plan
    due and one company in the CRM that someone looks after: for the others nobody can be given the task, or its result counted."""
    block = briefing.get("renewals") or {}
    option = next((o for o in block.get("options") or [] if o.get("play_key") == FOLLOW_UP_PLAY), None)
    if option is None or option.get("advice_only") or block.get("first") in (None, NO_CHANGE):
        return []
    return [d for d in block.get("due") or [] if d.get("reasons") and len(d.get("plans") or []) == 1 and (d.get("company") or {}).get("owner")]


def _order_item(order: dict[str, Any]) -> str:
    return f"{order['connector']}:{order['id']}"  # Two order systems can use the same number.


def _to_bring_forward(briefing: dict[str, Any]) -> list[dict[str, Any]]:
    """Orders that have all their goods and are only planned too late, soonest first, unless the briefing puts doing nothing first."""
    block = briefing.get("deliveries") or {}
    option = next((o for o in block.get("options") or [] if o.get("play_key") == PLAN_PLAY), None)
    return [] if option is None or option.get("advice_only") or block.get("first") in (None, NO_CHANGE) else [d for d in block.get("due") or [] if d.get("bring")]


def _changed_nothing(client: Any, org_id: str, run: dict[str, Any]) -> bool:
    """Whether a run that failed or was cancelled had sent nothing. Either can happen just after its change was made, and the
    run's own status doesn't say so; the receipt of what it sent and its steps after the approval do. What can't be told counts as sent."""
    if run.get("status") not in ("failed", "cancelled"):
        return False
    from app.services.run_stop_reason import step_unconfirmed

    # A step can be saved as failed though its change was made, when saving it is what failed.
    receipts = client.table("write_invoke_idempotency").select("dispatch_committed_at").eq("org_id", org_id).eq("authority_run_id", run["id"]).limit(100).execute().data or []
    if any(r.get("dispatch_committed_at") for r in receipts):
        return False
    steps = (client.table("workflow_steps").select("step_index,step_type,status,error_code,is_retryable").eq("org_id", org_id).eq("run_id", run["id"]).limit(100).execute().data or [])
    asked = [s["step_index"] for s in steps if "approval" in str(s.get("step_type"))]
    return not steps or (bool(asked) and not any(s["step_index"] > min(asked) and (s.get("status") == "completed" or step_unconfirmed(s)) for s in steps))


def _runs_of(client: Any, org_id: str, play_key: str) -> list[dict[str, Any]]:
    return (client.table("workflow_runs").select("id,status,parameters").eq("org_id", org_id).eq("parameters->play->>key", play_key)
            .order("created_at", desc=True).limit(500).execute().data or [])


def _why_not_follow_up(client: Any, org_id: str, runs: list[dict[str, Any]], customer: dict[str, Any], now: datetime) -> str | None:
    (plan,) = customer["plans"]
    due = moment(plan["due"])
    if due is None or due < now + SOONEST:
        return f"{customer['name']} is due too soon for a follow-up. Contact them directly."
    return _already(client, org_id, runs, {"SUBSCRIPTION_ID": plan["id"], "RENEWAL_DUE": plan["due"]}, f"A follow-up with {customer['name']}", "Another follow-up", f"One with {customer['name']}")


def _already(client: Any, org_id: str, runs: list[dict[str, Any]], same: dict[str, Any], this: str, another: str, one: str) -> str | None:
    """Asked for from an earlier briefing counts too: the same once more helps nobody."""
    for run in runs:
        asked = run.get("parameters") or {}
        if all(asked.get(k) == v for k, v in same.items()) and not _changed_nothing(client, org_id, run):
            return f"{this} {'is already waiting for approval' if run.get('status') in _WAITING else 'was already asked for'}."
    if under_way := next((r for r in runs if r.get("status") in ("pending_approval", "running")), None):  # Its workflow takes no other until then.
        return f"{another} {'is waiting for approval' if under_way['status'] == 'pending_approval' else 'has not finished yet'}. {one} can be asked for after it."
    return None


def _why_not_bring_forward(client: Any, org_id: str, runs: list[dict[str, Any]], order: dict[str, Any], now: datetime) -> str | None:
    due = moment(order["due"])
    if due is None or due < now + SOONEST:
        return f"Order {order['name']} is due too soon to plan it again from here. Look at it in your order system."
    return _already(client, org_id, runs, {"ORDER_ID": order["id"], "PROMISED_AT": order["due"], "ORDER_CONNECTION": order["connector"]},
                    f"An earlier date for order {order['name']}", "Another order's earlier date", f"One for {order['name']}")


def _plan_inputs(order: dict[str, Any]) -> dict[str, Any]:
    bring = order["bring"]
    return {"ORDER_ID": order["id"], "DELIVERY_ID": bring["delivery"], "ORDER_CONNECTION": order["connector"], "PROMISED_AT": order["due"], "PLANNED_AT": bring["planned"],
            "PLAN_FOR": order["due"], "GOODS": bring["goods"], "ORDERED": bring["ordered"]}


def _follow_up_inputs(customer: dict[str, Any], made: datetime, now: datetime) -> dict[str, Any]:
    (plan,), company = customer["plans"], customer["company"]
    due: datetime = moment(plan["due"])  # type: ignore[assignment]
    worth = f" ({money(customer['amount'], customer.get('currency'))})" if customer.get("amount") is not None else ""
    body = [f"{customer['name']}'s plan in billing is due to renew on {_day(due)}, {due.year}{worth}.", *(_WHY[r] for r in customer["reasons"] if r in _WHY),
            "Look at the account and talk to them before that date.", *([f"Company in HubSpot: {company['name']}."] if company.get("name") else []),
            f"Asked for from the Gravitre business briefing of {_day(made)}, which is as of that day."]
    return {"SUBSCRIPTION_ID": plan["id"], "RENEWAL_DUE": plan["due"], "BILLING_CONNECTION": customer["connector"], "COMPANY_ID": str(company["id"]), "CRM_CONNECTION": company["connector"],
            "TASK_SUBJECT": f"Renewal follow-up: {customer['name']}, due {_day(due)}", "TASK_BODY": escape(" ".join(body), quote=False),  # HubSpot shows it as HTML.
            "TASK_DUE": max(due - BEFOREHAND, now + SOONEST).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}


def with_ways_to_start(client: Any, org_id: str, briefing: dict[str, Any]) -> dict[str, Any]:
    """A saved briefing with, on what suggests something a Play does, where it can be asked for: this workspace's own Play, the listing
    it can be installed from, or why not now. Left out when there is neither, and when it can't be told: the goal is still there."""
    out = []
    for r in briefing.get("recommendations") or []:
        ask = _way_to_move if (r.get("goal") or {}).get("play") == MOVE_BUDGET else _way_to_follow_up if str(r.get("id")).endswith(":renewals_at_risk") else _way_to_bring_forward if str(r.get("id")).endswith(":orders_at_risk") else None
        try:
            start = ask(client, org_id, briefing) if ask else None
        except Exception:  # noqa: BLE001 - a briefing is shown whether or not this is known
            logger.warning("briefing_way_to_start_unread org_id=%s", org_id, exc_info=True)
            start = None
        out.append({**r, "start": start} if start else r)
    return {**briefing, "recommendations": out} if out else briefing


def _not_ready(client: Any, org_id: str, play_key: str, slug: str, briefing: dict[str, Any], now: datetime) -> tuple[bool, dict[str, str] | None]:
    """Whether a Play can't be started now, and what to say or show instead."""
    installed = (client.table("play_installations").select("id").eq("org_id", org_id).eq("environment_name", "production")
                 .eq("play_key", play_key).in_("status", ["draft", "ready", "active"]).limit(1).execute().data or [])
    if not installed:
        listed = (client.table("marketplace_assets").select("slug").eq("slug", slug).eq("status", "published").eq("visibility", "public").limit(1).execute().data or [])
        return True, {"listing": slug} if listed else None
    made = moment(briefing.get("generated_at"))
    if made is None or made < now - MAX_AGE:
        return True, {"waiting": "This briefing is over a week old. Refresh it to see what it suggests now."}
    return False, None


def _way_to_follow_up(client: Any, org_id: str, briefing: dict[str, Any]) -> dict[str, str] | None:
    return _first_way(client, org_id, briefing, FOLLOW_UP_PLAY, f"customer-success-play-{FOLLOW_UP_PLAY}", [(c["plans"][0]["id"], c["name"], c) for c in _to_follow_up(briefing)], _why_not_follow_up,
                      "A follow-up was already asked for, or is too late, for each of these customers that has an owner in HubSpot.")


def _way_to_bring_forward(client: Any, org_id: str, briefing: dict[str, Any]) -> dict[str, str] | None:
    return _first_way(client, org_id, briefing, PLAN_PLAY, f"customer-success-play-{PLAN_PLAY}", [(_order_item(o), o["name"], o) for o in _to_bring_forward(briefing)], _why_not_bring_forward,
                      "An earlier date was already asked for, or is too late, for each of these orders that has all its goods.")


def _first_way(client: Any, org_id: str, briefing: dict[str, Any], play_key: str, slug: str, each: list[tuple[str, str, dict[str, Any]]], why_not: Callable[..., str | None], none_left: str) -> dict[str, str] | None:
    """One at a time: the first that can be asked for and wasn't yet."""
    if not each:
        return None
    now = datetime.now(UTC)
    no, instead = _not_ready(client, org_id, play_key, slug, briefing, now)
    if no:
        return instead
    why, runs, again = None, _runs_of(client, org_id, play_key), ""
    for item, name, one in each:
        told = why_not(client, org_id, runs, one, now)
        if told is None:
            if not started_from(client, org_id, briefing.get("sweep_id"), play_key, item):
                return {"play": play_key, "item": item, "about": name}
            told = again = ALREADY_STARTED  # It changed nothing, so a newer briefing can offer it again.
        why = told if why is None or "can be asked for after it" in told else why  # That one says when the next can be.
    return {"waiting": why if len(each) == 1 or "after it" in str(why) else f"{none_left} Refresh the briefing to ask again for one that wasn't made." if again else none_left}  # type: ignore[dict-item]


def _way_to_move(client: Any, org_id: str, briefing: dict[str, Any]) -> dict[str, str] | None:
    option = next((o for o in (briefing.get("marketing_to_sales") or {}).get("options") or [] if o.get("play_key") == MOVE_BUDGET), None)
    if option is None or not option.get("moves"):
        return None
    now = datetime.now(UTC)
    no, instead = _not_ready(client, org_id, MOVE_BUDGET, f"growth-pipeline-play-{MOVE_BUDGET}", briefing, now)
    if no:
        return instead
    (move,) = option["moves"]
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
    earlier = (client.table("workflow_runs").select("id,status,parameters,created_at,completed_at").eq("org_id", org_id)
               .eq("parameters->play->>key", play_key).order("created_at", desc=True).limit(100).execute().data or [])
    for run in earlier:
        if _changed_nothing(client, org_id, run):
            continue
        done = moment(run.get("completed_at")) or (moment(run.get("created_at")) if run.get("status") in ("failed", "cancelled") else None)
        if done is None or run.get("status") in ("pending_approval", "awaiting_approval", "running", "verifying", "paused"):
            waits = run.get("status") in ("pending_approval", "awaiting_approval")
            raise BriefingOptionUnavailable(f"Another budget move {'is already waiting for approval' if waits else 'has not finished yet'}.")
        moved = run.get("parameters") or {}
        if done > now - MEASURED_OVER and campaigns & {moved.get("FROM_CAMPAIGN_ID"), moved.get("TO_CAMPAIGN_ID")}:
            raise BriefingOptionUnavailable(f"Budget was already moved for one of these campaigns on {_day(done)}. Its result can be counted from {_day(done + MEASURED_OVER)}; another move now would hide it.")


def _day(when: datetime) -> str:
    return f"{when:%B} {when.day}"
