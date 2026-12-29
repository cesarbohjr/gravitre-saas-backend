"""Creator revenue share ledger + Stripe Connect transfers (MKT-AUDIT-12.2)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from app.config import Settings
from app.workflows.audit import write_audit_event

AUDIT_PAYOUT_RECORDED = "marketplace.payout.recorded"
AUDIT_PAYOUT_TRANSFERRED = "marketplace.payout.transferred"
RESOURCE_TYPE_MARKETPLACE_PAYOUT = "marketplace_payout"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _default_platform_fee_bps(settings: Settings) -> int:
    return max(0, min(10_000, int(getattr(settings, "marketplace_platform_fee_bps", 2000) or 2000)))


def _split_amounts(gross_cents: int, platform_fee_bps: int) -> tuple[int, int]:
    platform_fee = (gross_cents * platform_fee_bps) // 10_000
    partner_earnings = max(0, gross_cents - platform_fee)
    return platform_fee, partner_earnings


def _load_publisher_id(client: Any, asset_id: str) -> tuple[str | None, str | None]:
    asset = (
        client.table("marketplace_assets")
        .select("publisher_id, marketplace_publishers(org_id)")
        .eq("id", asset_id)
        .limit(1)
        .execute()
    )
    if not asset.data:
        return None, None
    row = asset.data[0]
    publisher_id = str(row["publisher_id"]) if row.get("publisher_id") else None
    publisher = row.get("marketplace_publishers") or {}
    partner_org_id = publisher.get("org_id")
    return publisher_id, str(partner_org_id) if partner_org_id else None


def record_asset_purchase_payout(
    client: Any,
    settings: Settings,
    *,
    org_id: str,
    asset_id: str,
    entitlement_id: str,
    gross_cents: int,
    currency: str,
    checkout_session_id: str,
    publisher_org_id: str | None = None,
) -> dict[str, Any] | None:
    """One payout for one purchase, however often Stripe tells us about it, and at most one transfer for it."""
    del org_id  # reserved for future customer attribution
    if gross_cents <= 0:
        return None

    publisher_id, resolved_partner_org = _load_publisher_id(client, asset_id)
    if not publisher_id:
        return None

    partner_org_id = publisher_org_id or resolved_partner_org
    fee_bps = _default_platform_fee_bps(settings)
    platform_fee, partner_earnings = _split_amounts(gross_cents, fee_bps)

    payout_id = str(uuid5(NAMESPACE_URL, f"gravitre:marketplace-payout:{checkout_session_id}"))
    row = {
        "id": payout_id,
        "publisher_id": publisher_id,
        "partner_org_id": partner_org_id,
        "asset_id": asset_id,
        "gross_amount_cents": gross_cents,
        "platform_fee_cents": platform_fee,
        "partner_earnings_cents": partner_earnings,
        "currency": currency.lower(),
        "status": "pending",
        "notes": f"entitlement:{entitlement_id}",
        "created_at": _now_iso(),
    }
    # An older version gave payouts IDs that say nothing about the purchase. The note names it: each checkout has its own entitlement.
    known = client.table("marketplace_payouts").select("*").eq("notes", row["notes"]).limit(1).execute().data
    if known:
        _settle_known_payout(client, settings, dict(known[0]))
        return dict(known[0])
    try:
        inserted = client.table("marketplace_payouts").insert(row).execute()
    except Exception as exc:
        if getattr(exc, "code", None) != "23505" and "23505" not in str(exc) and "duplicate key" not in str(exc).lower():
            raise
        payout = dict(client.table("marketplace_payouts").select("*").eq("id", payout_id).limit(1).execute().data[0])
        _settle_known_payout(client, settings, payout)
        return payout
    if not inserted.data:
        return None
    payout = dict(inserted.data[0])
    if partner_org_id:
        write_audit_event(
            client,
            org_id=str(partner_org_id),
            actor_id=str(partner_org_id),
            action=AUDIT_PAYOUT_RECORDED,
            resource_type=RESOURCE_TYPE_MARKETPLACE_PAYOUT,
            resource_id=str(payout["id"]),
            metadata={
                "assetId": asset_id,
                "grossCents": gross_cents,
                "partnerEarningsCents": partner_earnings,
                "platformFeeCents": platform_fee,
                "entitlementId": entitlement_id,
            },
        )
    _maybe_transfer_payout(client, settings, payout)
    return payout


def _get_partner_account_row(client: Any, org_id: str) -> dict[str, Any] | None:
    result = (
        client.table("marketplace_partner_accounts")
        .select("*")
        .eq("org_id", org_id)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


def _settle_known_payout(client: Any, settings: Settings, payout: dict[str, Any]) -> None:
    """Send it if it certainly never was. If that isn't certain, make sure a person knows."""
    if payout.get("status") == "failed" and not payout.get("stripe_transfer_id"):
        _ask_a_person(client, payout, "found_unsettled")
    elif payout.get("status") == "pending" and UUID(str(payout["id"])).version != 5:
        # From the older version, which could stop between sending the money and saving that it had.
        _ask_a_person(client, payout, "from_an_older_version")
    else:
        _maybe_transfer_payout(client, settings, payout)


def _ask_a_person(client: Any, payout: dict[str, Any], why: str, transfer_id: str | None = None) -> None:
    """A transfer that isn't known to have been made, or not made, is never sent again by itself."""
    from app.billing.safety import record_billing_alert

    if why in ("found_unsettled", "from_an_older_version"):
        # Asked already, and that may name the transfer. Asking again would replace what it says.
        if client.table("billing_safety_alerts").select("id").eq("dedupe_key", _alert_key(payout)).limit(1).execute().data:
            return
    record_billing_alert(
        client,
        kind="marketplace_transfer_unconfirmed",
        key=_alert_key(payout),
        org_id=str(payout.get("partner_org_id") or "") or None,
        details={"payout_id": str(payout["id"]), "why": why, **({"stripe_transfer_id": transfer_id} if transfer_id else {})},
    )
    # Someone else may have been sending it just then, and have finished before the question was written.
    now = client.table("marketplace_payouts").select("status").eq("id", payout["id"]).limit(1).execute().data
    if now and now[0].get("status") == "transferred":
        _no_need_to_ask(client, payout)


def _alert_key(payout: dict[str, Any]) -> str:
    return f"marketplace_transfer:{payout['id']}"


def _no_need_to_ask(client: Any, payout: dict[str, Any]) -> None:
    from app.billing.safety import close_billing_alert

    close_billing_alert(client, _alert_key(payout))


def _maybe_transfer_payout(client: Any, settings: Settings, payout: dict[str, Any]) -> None:
    """Send a pending payout to the partner. Marked "failed" first and "transferred" once that is known, so nobody sends it
    twice: not a second request at the same moment, and not a retry after this stopped halfway."""
    if payout.get("status", "pending") != "pending":
        return
    partner_org_id = payout.get("partner_org_id")
    earnings = int(payout.get("partner_earnings_cents") or 0)

    def move(before: str, **change: Any) -> bool:
        return bool(client.table("marketplace_payouts").update(change).eq("id", payout["id"]).eq("status", before).execute().data)

    if not partner_org_id or earnings <= 0:
        move("pending", status="cancelled")
        return

    account = _get_partner_account_row(client, str(partner_org_id))
    if not account or account.get("connect_status") != "active" or not account.get("stripe_connect_account_id"):
        return

    if not (settings.stripe_secret_key or "").strip():
        return

    from app.billing.stripe_connect import create_connect_transfer

    if not move("pending", status="failed"):
        return  # Someone else is sending it.
    transfer_id = None
    try:
        transfer = create_connect_transfer(
            settings,
            amount_cents=earnings,
            currency=str(payout.get("currency") or "usd"),
            destination_account_id=str(account["stripe_connect_account_id"]),
            metadata={
                "payout_id": str(payout.get("id")),
                "asset_id": str(payout.get("asset_id") or ""),
                "partner_org_id": str(partner_org_id),
            },
            idempotency_key=f"marketplace-payout:{payout['id']}",
        )
        transfer_id = transfer.id
        move("failed", status="transferred", stripe_transfer_id=transfer_id)
        _no_need_to_ask(client, payout)
    except Exception as exc:  # noqa: BLE001 - the purchase stands; the transfer is a person's to settle
        _ask_a_person(client, payout, type(exc).__name__, transfer_id)
        return
    write_audit_event(
        client,
        org_id=str(partner_org_id),
        actor_id=str(partner_org_id),
        action=AUDIT_PAYOUT_TRANSFERRED,
        resource_type=RESOURCE_TYPE_MARKETPLACE_PAYOUT,
        resource_id=str(payout.get("id")),
        metadata={
            "stripeTransferId": transfer_id,
            "partnerEarningsCents": earnings,
            "assetId": str(payout.get("asset_id") or ""),
        },
    )


def sync_pending_payouts(client: Any, settings: Settings, *, partner_org_id: str) -> dict[str, Any]:
    """Send a publisher's pending payouts, and make sure a person knows about any that stopped halfway."""
    halfway = (client.table("marketplace_payouts").select("*").eq("partner_org_id", partner_org_id).eq("status", "failed")
               .is_("stripe_transfer_id", "null").execute())
    for row in halfway.data or []:
        _settle_known_payout(client, settings, dict(row))
    pending = (
        client.table("marketplace_payouts")
        .select("*")
        .eq("partner_org_id", partner_org_id)
        .eq("status", "pending")
        .execute()
    )
    transferred = 0
    failed = 0
    for row in pending.data or []:
        before = row.get("status")
        _settle_known_payout(client, settings, dict(row))
        after = (
            client.table("marketplace_payouts")
            .select("status")
            .eq("id", row["id"])
            .limit(1)
            .execute()
        )
        status_value = (after.data or [{}])[0].get("status")
        if status_value == "transferred" and before != "transferred":
            transferred += 1
        elif status_value == "failed":
            failed += 1
    return {"transferred": transferred, "failed": failed, "pendingReviewed": len(pending.data or [])}


def get_publisher_payout_summary(client: Any, partner_org_id: str) -> dict[str, Any]:
    rows = (
        client.table("marketplace_payouts")
        .select("gross_amount_cents, platform_fee_cents, partner_earnings_cents, status")
        .eq("partner_org_id", partner_org_id)
        .execute()
    )
    data = rows.data or []
    gross = sum(int(r.get("gross_amount_cents") or 0) for r in data)
    platform_fees = sum(int(r.get("platform_fee_cents") or 0) for r in data)
    earnings = sum(int(r.get("partner_earnings_cents") or 0) for r in data)
    transferred = sum(
        int(r.get("partner_earnings_cents") or 0)
        for r in data
        if r.get("status") == "transferred"
    )
    pending_count = sum(1 for r in data if r.get("status") == "pending")
    failed_count = sum(1 for r in data if r.get("status") == "failed")
    return {
        "grossCents": gross,
        "platformFeeCents": platform_fees,
        "partnerEarningsCents": earnings,
        "transferredCents": transferred,
        "pendingTransferCents": max(0, earnings - transferred),
        "payoutCount": len(data),
        "pendingPayoutCount": pending_count,
        "failedPayoutCount": failed_count,
    }


def list_recent_asset_payouts(
    client: Any,
    partner_org_id: str,
    *,
    limit: int = 10,
) -> list[dict[str, Any]]:
    limit = max(1, min(limit, 50))
    rows = (
        client.table("marketplace_payouts")
        .select(
            "id, asset_id, gross_amount_cents, partner_earnings_cents, status, currency, created_at, "
            "marketplace_assets(slug, title)"
        )
        .eq("partner_org_id", partner_org_id)
        .order("created_at", desc=True)
        .limit(limit)
        .execute()
    )
    results: list[dict[str, Any]] = []
    for row in rows.data or []:
        asset = row.get("marketplace_assets") or {}
        results.append(
            {
                "id": row["id"],
                "assetId": row.get("asset_id"),
                "assetSlug": asset.get("slug"),
                "assetTitle": asset.get("title"),
                "grossCents": int(row.get("gross_amount_cents") or 0),
                "partnerEarningsCents": int(row.get("partner_earnings_cents") or 0),
                "status": row.get("status") or "pending",
                "currency": row.get("currency") or "usd",
                "createdAt": row.get("created_at"),
            }
        )
    return results
