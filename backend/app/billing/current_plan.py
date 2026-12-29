"""Which of a workspace's Stripe subscriptions counts, decided from all of them as Stripe has them now.

Stripe's events come late, twice and out of order, and a workspace can have more than one subscription: an old one, a new
one, and one for each payment form that was opened. An event is only the reason to look. What is saved is decided here,
saved, and decided again after saving. With several events handled at once, whoever saves last has looked after saving, so
what stays is true.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

import stripe

from app.billing.stripe import init_stripe
from app.config import Settings
from app.core.logging import get_logger

logger = get_logger(__name__)

PAID = {"active", "trialing"}
BEHIND = {"past_due", "unpaid", "paused"}
_CHANGES = ("id", "status", "items", "current_period_end", "trial_end", "cancel_at_period_end")
SAVE, END = "save", "end"


def _customer(data: dict[str, Any]) -> str:
    customer = data.get("customer")
    return str((customer.get("id") if isinstance(customer, dict) else customer) or "")


def with_period(subscription: Any) -> dict[str, Any]:
    """As a plain dict, with the period where we read it. Newer versions of Stripe keep it on the item."""
    data = dict(subscription.to_dict() if hasattr(subscription, "to_dict") else subscription)
    data["customer"] = _customer(data)
    first = ((data.get("items") or {}).get("data") or [{}])[0]
    for end in ("current_period_start", "current_period_end"):
        if not data.get(end) and isinstance(first, dict):
            data[end] = first.get(end)
    return data


def _plans_at_stripe(settings: Settings, customers: list[str], seen: dict[str, Any]) -> list[dict[str, Any]]:
    """Every subscription of these customers. If they can't be read the event fails, and Stripe sends it again."""
    init_stripe(settings)
    found: list[dict[str, Any]] = []
    for customer in customers:
        try:
            found += [with_period(s) for s in stripe.Subscription.list(customer=customer, status="all", limit=100).auto_paging_iter()]
        except stripe.InvalidRequestError as exc:
            if getattr(exc, "code", None) != "resource_missing":
                raise
            logger.warning("stripe_customer_unknown")  # Deleted, or saved from another Stripe account: it pays for nothing here.
    if str(seen.get("id") or "") not in {str(s.get("id")) for s in found}:
        # Deleting a customer ends their plans, and Stripe may then have no list for them. The plan itself can still be read.
        one = with_period(stripe.Subscription.retrieve(str(seen.get("id"))))
        if one["customer"] == _customer(seen) and str(one.get("id")) == str(seen.get("id")):
            return [*found, one]
        raise ValueError("Stripe subscription does not match its event")
    return found


def _belongs(subscription: dict[str, Any], org_id: str) -> bool:
    from app.billing.msp_billing import WHOLESALE_KIND

    meta = subscription.get("metadata") or {}
    return str(meta.get("org_id") or org_id) == org_id and str(meta.get("gravitre_kind") or "") != WHOLESALE_KIND


def decide(plans: list[dict[str, Any]], row: dict[str, Any] | None, seen: str) -> tuple[str, dict[str, Any]] | None:
    """What to save for the workspace whose saved billing is ``row``: a subscription, the end of its plan, or nothing."""
    newest = sorted(plans, key=lambda p: (int(p.get("created") or 0), str(p.get("id"))), reverse=True)
    by_id = {str(p.get("id")): p for p in newest}
    if row is None:  # Signing up makes one, so there is no plan or trial here to protect.
        paid = next((p for p in newest if p.get("status") in PAID), by_id[seen])
        return (END if paid.get("status") == "canceled" else SAVE), paid
    if row.get("billing_source") == "msp":
        return None  # A partner pays for this workspace. Its own old plans are not what it runs on.
    if paid := next((p for p in newest if p.get("status") in PAID), None):
        return SAVE, paid
    standing, saved = str(row.get("billing_status") or "").lower(), str(row.get("stripe_subscription_id") or "")
    if saved and saved not in by_id and standing in PAID:
        return None  # Its plan is one these customers don't have, so nothing here says it ended.
    if behind := next((p for p in newest if p.get("status") in BEHIND), None):
        return SAVE, behind
    # Nothing is paid or owed: only plans that ended, and payment forms, which neither give access nor end any.
    if saved in by_id:
        status = by_id[saved].get("status")
        if status == "canceled":
            return END, by_id[saved]
        # Rows saved as pending before payment forms were ignored still end when their form expires.
        return (SAVE, by_id[saved]) if status == "incomplete_expired" and standing in {"pending", "incomplete"} else None
    # A trial of our own has no subscription. A paid plan saved without one can't be told apart from the one that ended.
    if not saved and by_id[seen].get("status") == "canceled" and standing not in {"trialing", "cancelled"}:
        return END, by_id[seen]
    return None


def settle_plan(client: Any, settings: Settings, org_id: str, seen: dict[str, Any],
                save: Callable[[str, dict[str, Any]], None]) -> dict[str, Any]:
    """Save what counts for this workspace now, and return the subscription the event was about as it is now."""
    done: Any = None
    for _ in range(5):
        rows = client.table("org_billing").select("*").eq("org_id", org_id).limit(1).execute().data
        row = dict(rows[0]) if rows else None
        customers = list(dict.fromkeys(c for c in (_customer(seen), str((row or {}).get("stripe_customer_id") or "")) if c))
        everything = _plans_at_stripe(settings, customers, seen)
        plans = [p for p in everything if _belongs(p, org_id)]
        now = next(p for p in everything if str(p.get("id")) == str(seen.get("id")))
        if now not in plans:
            raise ValueError("Stripe subscription belongs to another workspace")
        what = decide(plans, row, str(seen["id"]))
        if what is None and _half_ended(client, org_id, row):
            save(END, now)
            continue
        if what is None or (key := (what[0], *(what[1].get(k) for k in _CHANGES))) == done:
            _say_if_paid_twice(client, org_id, plans)
            return now
        save(*what)
        done = key
    raise RuntimeError("Stripe subscriptions kept changing")


def _half_ended(client: Any, org_id: str, row: dict[str, Any] | None) -> bool:
    """A plan is saved in two places. Two events at once can end it in one and leave it paid in the other."""
    if not row or row.get("billing_status") != "cancelled" or row.get("stripe_subscription_id"):
        return False
    rows = client.table("subscriptions").select("stripe_subscription_id").eq("org_id", org_id).limit(1).execute().data
    return bool(rows and rows[0].get("stripe_subscription_id"))


def _say_if_paid_twice(client: Any, org_id: str, plans: list[dict[str, Any]]) -> None:
    paid = sorted(str(p["id"]) for p in plans if p.get("status") in PAID)
    if len(paid) > 1:
        from app.billing.safety import record_billing_alert

        record_billing_alert(client, kind="two_paid_subscriptions", key=":".join(["two_paid", *paid]), org_id=org_id,
                             details={"subscription_ids": paid})
