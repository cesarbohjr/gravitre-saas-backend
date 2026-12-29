from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Annotated, Any

import stripe
from fastapi import APIRouter, Depends, HTTPException, Request, status
from supabase import create_client
from app.core.db import shared_service_client

from app.billing.service import (
    DEFAULT_PLAN_CODE,
    resolve_org_id_from_checkout_metadata,
    resolve_org_id_from_stripe_customer,
)
from app.billing.current_plan import END, settle_plan, with_period
from app.billing.stripe import plan_code_for_price, verify_webhook
from app.billing.webhook_idempotency import (
    claim_webhook_event,
    finish_webhook_event,
    release_webhook_event_claim,
)
from app.config import Settings, get_settings
from app.core.logging import get_logger
from app.core.org_state_cache import clear_org_state_caches, invalidate_org_state

logger = get_logger(__name__)

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])

# subscriptions.status CHECK allows only these values (see monetization migration).
_ALLOWED_SUBSCRIPTION_STATUSES = frozenset(
    {"active", "past_due", "canceled", "trialing", "inactive"}
)
_STRIPE_SUBSCRIPTION_STATUS_MAP = {
    "active": "active",
    "trialing": "trialing",
    "past_due": "past_due",
    "canceled": "canceled",
    "cancelled": "canceled",
    "incomplete": "inactive",
    "incomplete_expired": "inactive",
    "unpaid": "past_due",
    "paused": "inactive",
}
_VALID_BILLING_PLAN_CODES = frozenset({"node", "control", "command", "enterprise"})


def _to_iso(ts: int | None) -> str | None:
    if not ts:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def _sanitize_org_id(org_id: str | None) -> str | None:
    value = str(org_id or "").strip()
    return value or None


def _normalize_subscription_status(stripe_status: str | None) -> str:
    """Map Stripe subscription.status to subscriptions.status CHECK values."""
    normalized = str(stripe_status or "active").strip().lower()
    mapped = _STRIPE_SUBSCRIPTION_STATUS_MAP.get(normalized, normalized)
    if mapped in _ALLOWED_SUBSCRIPTION_STATUSES:
        return mapped
    logger.warning(
        "Unknown Stripe subscription status %r; storing as inactive", stripe_status
    )
    return "inactive"


def _normalize_billing_plan_code(plan_code: str | None) -> str | None:
    """Return a billing_plans FK-safe code, or None when unknown."""
    normalized = _normalize_tier(plan_code)
    if normalized in _VALID_BILLING_PLAN_CODES:
        return normalized
    return None


def _normalize_tier(raw_tier: str | None) -> str:
    value = (raw_tier or "free").strip().lower()
    if value in {"starter"}:
        return "node"
    if value in {"growth"}:
        return "control"
    if value in {"scale", "enterprise"}:
        return "command"
    if value in {"node", "control", "command", "free"}:
        return value
    return "free"


def _plan_from_price(settings: Settings, price_id: str | None) -> str | None:
    """Map a Stripe price id to a plan code. None when unknown (do not invent free/node).

    Includes grandfathered (pre–2026-08) Price ids so existing subscriptions keep
    resolving after checkout env vars point at the new list Prices.
    """
    plan = plan_code_for_price(settings, price_id)
    if not plan:
        return None
    return _normalize_tier(plan)


def _licensed_base_price_id(data: dict[str, Any]) -> str | None:
    """Return the first non-metered recurring price id on a Stripe subscription object."""
    items = (data.get("items") or {}).get("data") or []
    for item in items:
        price = item.get("price") if isinstance(item, dict) else None
        if not isinstance(price, dict):
            continue
        recurring = (
            price.get("recurring") if isinstance(price.get("recurring"), dict) else {}
        )
        if str(recurring.get("usage_type") or "").lower() == "metered":
            continue
        price_id = str(price.get("id") or "").strip()
        if price_id:
            return price_id
    return None


def _plan_from_subscription_items(
    settings: Settings, data: dict[str, Any]
) -> str | None:
    """Pick the first known *base* plan price from subscription items (skip metered)."""
    items = (data.get("items") or {}).get("data") or []
    for item in items:
        price = item.get("price") if isinstance(item, dict) else None
        price_id = (price or {}).get("id") if isinstance(price, dict) else None
        if isinstance(price, dict):
            recurring = (
                price.get("recurring")
                if isinstance(price.get("recurring"), dict)
                else {}
            )
            if str(recurring.get("usage_type") or "").lower() == "metered":
                continue
        mapped = _plan_from_price(settings, price_id)
        if mapped and mapped != "free":
            return mapped
    return None


def _resolve_plan_code(
    settings: Settings,
    data: dict[str, Any],
    metadata: dict[str, Any] | None = None,
) -> str | None:
    meta = metadata if isinstance(metadata, dict) else {}
    # Prefer live subscription items over metadata so upgrades always win even if
    # stale checkout metadata still says "node".
    from_items = _plan_from_subscription_items(settings, data)
    if from_items:
        return _normalize_billing_plan_code(from_items)
    from_meta = _normalize_billing_plan_code(meta.get("plan_code") if meta else None)
    if from_meta:
        return from_meta
    return None


def _stripe_event_dict(event: Any) -> dict[str, Any]:
    if hasattr(event, "to_dict"):
        return event.to_dict()
    if isinstance(event, dict):
        return event
    return dict(event)


def _resolve_org_id(
    client, data: dict[str, Any], metadata: dict[str, Any]
) -> str | None:
    org_id = str(metadata.get("org_id") or "").strip() or None
    if org_id:
        return org_id
    org_id = resolve_org_id_from_checkout_metadata(client, metadata)
    if org_id:
        return org_id
    return resolve_org_id_from_stripe_customer(client, data.get("customer"))


def _write_event(
    client,
    org_id: str | None,
    event_type: str,
    payload: Any,
    status_value: str = "success",
) -> None:
    if not org_id:
        return
    client.table("billing_events").insert(
        {
            "org_id": org_id,
            "action": event_type,
            "event_type": event_type,
            "status": status_value,
            "payload": _stripe_event_dict(payload),
        }
    ).execute()


def _apply_subscription_deleted(
    client,
    *,
    org_id: str | None,
    data: dict[str, Any],
) -> None:
    """Write the complete terminal cancel state for a deleted Stripe subscription.

    Partial updates (status-only) leave plan_code/tier/price looking like an active
    paid plan on Billing & Plan — same class of accuracy bug as stale stripe_price_id.
    """
    now = datetime.now(timezone.utc).isoformat()
    subscription_id = str(data.get("id") or "").strip() or None
    customer_id = data.get("customer")
    post_cancel_plan = DEFAULT_PLAN_CODE

    subscription_payload: dict[str, Any] = {
        "status": "canceled",
        "tier": post_cancel_plan,
        "stripe_subscription_id": None,
        "updated_at": now,
    }
    if customer_id:
        subscription_payload["stripe_customer_id"] = customer_id

    org_billing_payload: dict[str, Any] = {
        "billing_status": "cancelled",
        "plan_code": post_cancel_plan,
        "stripe_price_id": None,
        "stripe_subscription_id": None,
        "cancel_at_period_end": False,
        "updated_at": now,
    }
    if customer_id:
        org_billing_payload["stripe_customer_id"] = customer_id

    if org_id:
        subscription_payload["org_id"] = org_id
        org_billing_payload["org_id"] = org_id
        client.table("subscriptions").upsert(
            subscription_payload, on_conflict="org_id"
        ).execute()
        client.table("org_billing").upsert(
            org_billing_payload, on_conflict="org_id"
        ).execute()
        return

    # Fallback when metadata/customer lookup failed: match on Stripe subscription id.
    if subscription_id:
        client.table("subscriptions").update(subscription_payload).eq(
            "stripe_subscription_id", subscription_id
        ).execute()
        client.table("org_billing").update(org_billing_payload).eq(
            "stripe_subscription_id", subscription_id
        ).execute()


def _customer_is_theirs(client, settings: Settings, org_id: str, customer: str, subscription: str) -> bool:
    """Whether this Stripe customer was made for this workspace by someone signed in to it.

    A subscription names its workspace, but one started without signing in named whatever its buyer typed. We mark the
    customer when we make it, so that is what is asked, unless the workspace has already saved this customer or this subscription.
    A customer that no longer exists can't say, so it isn't: refunding a stranger by deleting them must not touch the workspace.
    """
    rows = client.table("org_billing").select("stripe_customer_id,stripe_subscription_id").eq("org_id", org_id).limit(1).execute().data
    saved = str((rows[0].get("stripe_customer_id") if rows else "") or "")
    if saved == customer or (subscription and rows and rows[0].get("stripe_subscription_id") == subscription):
        return True
    from app.billing.stripe import init_stripe

    init_stripe(settings)
    try:
        found = stripe.Customer.retrieve(customer)
    except stripe.InvalidRequestError as exc:
        if getattr(exc, "code", None) != "resource_missing":
            raise
        return False
    if found.get("deleted"):
        return False
    made_for = found.get("metadata") or {}
    return str(made_for.get("signup_flow") or "") != "public_checkout" and str(made_for.get("org_id") or org_id) == org_id


def _hold_for_a_person(client, event_type: str, data: dict[str, Any]) -> None:
    """A payment that proves no workspace changes none. A platform admin matches or refunds it.

    If it can't be noted this fails, so that Stripe sends the event again.
    """
    about = str(data.get("subscription") or data.get("id") or "")
    client.rpc("record_billing_safety_alert", {
        "p_key": f"payment_without_workspace:{about}", "p_org_id": None, "p_kind": "payment_without_workspace",
        "p_details": {"object_id": about, "event_type": event_type},
    }).execute()


def _settle(client, settings: Settings, org_id: str, seen: dict[str, Any], metadata: dict[str, Any]) -> dict[str, Any]:
    """Save the plan that counts for this workspace now, whatever made us look. See app/billing/current_plan.py."""

    def save(what: str, data: dict[str, Any]) -> None:
        if what == END:
            _apply_subscription_deleted(client, org_id=org_id, data=data)
            return
        # What Stripe has now comes first. The event's own notes only fill gaps, and only for its own subscription.
        notes = {**(metadata if str(data.get("id")) == str(seen.get("id")) else {}), **(data.get("metadata") or {})}
        _save_subscription(client, settings, org_id, data, notes)

    return settle_plan(client, settings, org_id, seen, save)


def _save_subscription(client, settings: Settings, org_id: str, data: dict[str, Any], metadata: dict[str, Any]) -> None:
    items = (data.get("items") or {}).get("data") or []
    plan_code = _resolve_plan_code(settings, data, metadata)
    price_id = _licensed_base_price_id(data)
    now = datetime.now(timezone.utc).isoformat()
    period_end = _to_iso(data.get("trial_end") if data.get("status") == "trialing" else data.get("current_period_end"))
    same = {"org_id": org_id, "stripe_customer_id": data.get("customer"), "stripe_subscription_id": data.get("id"),
            "current_period_end": period_end, "updated_at": now}
    client.table("subscriptions").upsert({
        **same,
        "status": _normalize_subscription_status(data.get("status")),
        "current_period_start": _to_iso(data.get("current_period_start")),
        "seat_count": int((items[0] if items else {}).get("quantity") or data.get("quantity") or 1),
        **({"tier": plan_code} if plan_code else {}),
    }, on_conflict="org_id").execute()
    client.table("org_billing").upsert({
        **same,
        "billing_status": "pending" if data.get("status") == "incomplete" else data.get("status") or "active",
        "cancel_at_period_end": bool(data.get("cancel_at_period_end") or False),
        **({"plan_code": plan_code} if plan_code else {}),
        **({"stripe_price_id": price_id} if price_id else {}),
    }, on_conflict="org_id").execute()


def _process_stripe_event(
    client,
    settings: Settings,
    event_type: str,
    data: dict[str, Any],
    metadata: dict[str, Any],
    org_id: str | None,
    event: Any,
) -> None:
    if str(metadata.get("signup_flow") or "") == "public_checkout":
        # Started by someone who wasn't signed in, so what it says about a workspace or a person proves nothing. We no
        # longer offer it. Only a payment is worth a person's time.
        if event_type in {"checkout.session.completed", "checkout.session.async_payment_succeeded"} or event_type.startswith("customer.subscription."):
            _hold_for_a_person(client, event_type, data)
        return
    org_id = org_id or _resolve_org_id(client, data, metadata)
    try:
        _apply_stripe_event(client, settings, event_type, data, metadata, org_id, event)
    finally:
        # Billing/plan rows may have changed (even on a partial failure): drop the
        # org's cached billing status / entitlements / me / billing-gate entries.
        if org_id:
            invalidate_org_state(org_id)
        elif event_type == "customer.subscription.deleted":
            # Fallback path matched rows by subscription id; the org is unknown.
            clear_org_state_caches()


def _apply_stripe_event(
    client,
    settings: Settings,
    event_type: str,
    data: dict[str, Any],
    metadata: dict[str, Any],
    org_id: str | None,
    event: Any,
) -> None:
    # MSP wholesale subscriptions belong to the partner program, never to the
    # MSP's own org_billing row; handle them separately and stop here.
    from app.billing.msp_billing import apply_wholesale_event, is_wholesale_event

    if is_wholesale_event(client, event_type, data, metadata):
        apply_wholesale_event(client, settings, event_type, data, metadata)
        return

    if event_type == "checkout.session.async_payment_failed":
        from app.marketplace.entitlements import drop_unpaid_entitlement

        drop_unpaid_entitlement(client, session=data)

    if event_type in {
        "checkout.session.completed",
        "checkout.session.async_payment_succeeded",
    }:
        from app.marketplace.entitlements import fulfill_entitlement_from_checkout
        from app.billing.voice_topup import fulfill_voice_minutes_topup

        marketplace_entitlement = fulfill_entitlement_from_checkout(
            client, settings, session=data
        )
        if marketplace_entitlement:
            _write_event(
                client,
                org_id,
                "marketplace.checkout.completed",
                {"entitlement": marketplace_entitlement, "sessionId": data.get("id")},
            )
        voice_topup = fulfill_voice_minutes_topup(client, session=data)
        if voice_topup:
            _write_event(
                client,
                org_id or voice_topup.get("org_id"),
                "billing.voice_minutes_topup.completed",
                {"topup": voice_topup, "sessionId": data.get("id")},
            )
        subscription_id = data.get("subscription")
        customer_id = data.get("customer")
        # A marketplace add-on has a subscription of its own. It is never the workspace's plan.
        if org_id and subscription_id and metadata.get("checkout_kind") != "marketplace_asset":
            # Stripe is authoritative: a completed Checkout session does not
            # imply an active subscription (especially for trials or failed
            # first invoices). Verify live subscription status and customer.
            from app.billing.stripe import init_stripe

            init_stripe(settings)
            stripe_subscription = stripe.Subscription.retrieve(str(subscription_id))
            stripe_customer = stripe_subscription.get("customer")
            if isinstance(stripe_customer, dict):
                stripe_customer = stripe_customer.get("id")
            if str(stripe_customer or "") != str(customer_id or ""):
                raise ValueError("Stripe checkout customer does not match subscription")
            remote_status = str(stripe_subscription.get("status") or "").lower()
            if remote_status not in {
                "active",
                "trialing",
                "incomplete",
                "incomplete_expired",
                "past_due",
                "unpaid",
                "canceled",
                "paused",
            }:
                raise ValueError("Stripe checkout subscription status unavailable")
            # Paying never changes who belongs to a workspace or owns it: signing up and being invited do that.
            if not _customer_is_theirs(client, settings, org_id, str(customer_id or ""), str(subscription_id)):
                _hold_for_a_person(client, event_type, data)
                return
            current = _settle(client, settings, org_id, {**with_period(stripe_subscription), "id": str(subscription_id)}, metadata)
            remote_status = str(current.get("status") or "").lower()
            # Only signed Stripe Checkout completion can consume a founder grant.
            # Customer-supplied checkout parameters never grant promotions.
            if getattr(
                settings, "commercial_offers_enabled", False
            ) and remote_status in {"active", "trialing"}:
                grant_id = str(metadata.get("offer_grant_id") or "").strip()
                if grant_id:
                    from app.billing.commercial_offers import redeem_checkout_offer

                    if redeem_checkout_offer(
                        client,
                        org_id,
                        grant_id,
                        str(subscription_id),
                        attempt_id=metadata.get("offer_attempt_id"),
                    ):
                        _write_event(
                            client,
                            org_id,
                            "billing.founder_offer.redeemed",
                            {
                                "grant_id": grant_id,
                                "subscription_id": str(subscription_id),
                            },
                        )

    changed = event_type in {"customer.subscription.created", "customer.subscription.updated"}
    if org_id and (changed or event_type == "customer.subscription.deleted"):
        if not _customer_is_theirs(client, settings, org_id, with_period(data)["customer"], str(data.get("id") or "")):
            _hold_for_a_person(client, event_type, data)
            return
        data = _settle(client, settings, org_id, data, metadata)
    # Asynchronous payment methods may activate after Checkout completion.
    # Subscription lifecycle events can redeem a founder grant once Stripe
    # confirms active/trialing, including when events arrive out of order.
    if (
        event_type in {"customer.subscription.created", "customer.subscription.updated"}
        and org_id
        and getattr(settings, "commercial_offers_enabled", False)
        and str(data.get("status") or "") in {"active", "trialing"}
    ):
        grant_id = str((data.get("metadata") or {}).get("offer_grant_id") or "").strip()
        if grant_id:
            from app.billing.commercial_offers import redeem_checkout_offer

            if redeem_checkout_offer(
                client,
                org_id,
                grant_id,
                str(data.get("id") or ""),
                attempt_id=(data.get("metadata") or {}).get("offer_attempt_id"),
            ):
                _write_event(
                    client,
                    org_id,
                    "billing.founder_offer.redeemed",
                    {"grant_id": grant_id, "subscription_id": str(data.get("id"))},
                )

    if event_type == "customer.subscription.deleted" and not org_id:
        _apply_subscription_deleted(client, org_id=None, data=data)

    # Invoice payment events are audit evidence, not subscription lifecycle
    # transitions. Stripe subscription events control local paid status; late
    # invoice notifications must never reactivate an expired subscription.

    if event_type == "account.updated":
        from app.services.marketplace_billing_service import (
            handle_connect_account_updated,
        )

        handle_connect_account_updated(
            client, settings, data if isinstance(data, dict) else {}
        )

    # Public promo-code redemption evidence (exactly once, never raises).
    from app.billing.promotion_codes import record_redemptions_from_event

    for promo_id in record_redemptions_from_event(
        client, settings, event_type, data, org_id
    ):
        _write_event(
            client,
            org_id,
            "billing.promotion_code.redeemed",
            {"promotion_code_id": promo_id, "source_event": event_type},
        )

    _write_event(client, org_id, event_type, event)


@router.post("/stripe")
async def stripe_webhook(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    if not settings.stripe_webhook_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Stripe webhook secret is not configured",
        )

    payload_bytes = await request.body()
    signature = request.headers.get("stripe-signature")
    try:
        event = verify_webhook(settings, payload_bytes, signature)
    except stripe.error.SignatureVerificationError as exc:
        logger.warning("Stripe webhook signature verification failed: %s", exc)
        raise HTTPException(
            status_code=400, detail="Invalid Stripe webhook signature"
        ) from exc
    except ValueError as exc:
        logger.warning("Stripe webhook payload invalid: %s", exc)
        raise HTTPException(
            status_code=400, detail="Invalid Stripe webhook payload"
        ) from exc

    stripe_event_id = str(getattr(event, "id", None) or event.get("id") or "")
    event_type = str(getattr(event, "type", None) or event.get("type") or "")
    data = event.get("data", {}).get("object", {}) or {}
    metadata = data.get("metadata") or {}
    org_id = _sanitize_org_id(metadata.get("org_id"))

    if not stripe_event_id:
        raise HTTPException(status_code=400, detail="Stripe event id missing")

    from app.billing.safety import close_billing_alert

    client = shared_service_client(settings, create_client)

    try:
        standing, claim = claim_webhook_event(client, stripe_event_id, event_type, org_id)
    except Exception as exc:
        logger.exception("Stripe webhook idempotency storage unavailable for %s", stripe_event_id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Stripe webhook processing temporarily unavailable",
        ) from exc
    if standing == "done":
        logger.info("Skipping duplicate Stripe webhook event %s", stripe_event_id)
        return {"status": "already_processed", "received": True}
    if claim is None:
        # Not "received": if the server working on it stops, Stripe has to send it again.
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This event is being processed")

    try:
        # It asks Stripe several times. In a thread, so nobody else's request waits for that.
        await asyncio.to_thread(
            _process_stripe_event, client, settings, event_type, data, metadata, org_id, event
        )
        finish_webhook_event(client, stripe_event_id, claim)
        close_billing_alert(client, f"webhook:{stripe_event_id}")  # From a try that failed.
    except Exception as exc:
        from app.billing.safety import record_billing_alert

        record_billing_alert(
            client,
            kind="stripe_webhook_failed",
            key=f"webhook:{stripe_event_id}",
            org_id=org_id,
            details={
                "event_id": stripe_event_id,
                "event_type": event_type,
                "error_class": type(exc).__name__,
            },
        )
        try:
            release_webhook_event_claim(client, stripe_event_id, claim)
        except Exception:  # noqa: BLE001 - the claim runs out by itself and Stripe's next try takes it over
            logger.exception("Stripe event %s could not be given back", stripe_event_id)
        logger.exception(
            "Stripe webhook processing failed for event %s (%s)",
            stripe_event_id,
            event_type,
        )
        raise

    return {"received": True}
