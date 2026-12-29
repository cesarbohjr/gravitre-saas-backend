"""Stripe webhook event idempotency helpers."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from supabase import Client

from app.core.logging import get_logger

logger = get_logger(__name__)

TABLE = "stripe_webhook_events"
# Far longer than an event takes. Stripe sends an unanswered event again for days.
CLAIM_LASTS = timedelta(minutes=10)


def _is_missing_table_error(exc: Exception) -> bool:
    message = str(exc).lower()
    return (
        "does not exist" in message
        or "could not find the table" in message
        or "schema cache" in message
        or "pgrst205" in message
    )


def check_webhook_idempotency_table(client: Client) -> dict[str, Any]:
    """Probe whether stripe_webhook_events exists and is readable."""
    try:
        client.table(TABLE).select("stripe_event_id,claim_id").limit(1).execute()
        return {"table": TABLE, "reachable": True, "error": None}
    except Exception as exc:
        if _is_missing_table_error(exc):
            return {
                "table": TABLE,
                "reachable": False,
                "error": "table_missing",
                "detail": str(exc),
            }
        return {
            "table": TABLE,
            "reachable": False,
            "error": "query_failed",
            "detail": str(exc),
        }


def _refuse_without_storage(exc: Exception) -> None:
    if _is_missing_table_error(exc):
        logger.error("stripe_webhook_events table or column missing; refusing unprotected webhook processing")
        raise RuntimeError("Stripe webhook idempotency storage unavailable") from exc


def _saved(client: Client, stripe_event_id: str) -> dict[str, Any] | None:
    try:
        rows = client.table(TABLE).select("stripe_event_id,claim_id,processed_at").eq("stripe_event_id", stripe_event_id).limit(1).execute().data
    except Exception as exc:
        _refuse_without_storage(exc)
        raise
    return rows[0] if rows else None


def _ran_out(row: dict[str, Any]) -> bool:
    try:
        begun = datetime.fromisoformat(str(row.get("processed_at")).replace("Z", "+00:00"))
        return datetime.now(timezone.utc) - begun > CLAIM_LASTS
    except (TypeError, ValueError):  # When it began isn't known: Stripe keeps asking, and a person can look.
        return False


def claim_webhook_event(client: Client, stripe_event_id: str, event_type: str, org_id: str | None) -> tuple[str, str | None]:
    """Who works on this event: ("mine", claim), ("done", None), or ("busy", None) while another server does.

    A claim left by a server that stopped runs out, and one caller takes it over.
    """
    claim, now = str(uuid4()), datetime.now(timezone.utc).isoformat()
    row = _saved(client, stripe_event_id)
    if row is None:
        try:
            client.table(TABLE).insert({
                "stripe_event_id": stripe_event_id, "event_type": event_type, "org_id": org_id, "claim_id": claim, "processed_at": now,
            }).execute()
            return "mine", claim
        except Exception as exc:
            if "duplicate key" not in str(exc).lower() and "23505" not in str(exc):
                _refuse_without_storage(exc)
                raise
        row = _saved(client, stripe_event_id)
        if row is None:  # Whoever had it just gave it back.
            return "busy", None
    if not row.get("claim_id"):
        return "done", None
    if not _ran_out(row):
        return "busy", None
    taken = (client.table(TABLE).update({"claim_id": claim, "processed_at": now}).eq("stripe_event_id", stripe_event_id)
             .eq("claim_id", row["claim_id"]).execute().data)
    if not taken:
        return "busy", None
    logger.warning("Stripe event %s was left unfinished and is taken over", stripe_event_id)
    return "mine", claim


def finish_webhook_event(client: Client, stripe_event_id: str, claim: str) -> None:
    """The event was processed. Does nothing if another server has taken the claim over: that one says so itself."""
    client.table(TABLE).update({"claim_id": None, "processed_at": datetime.now(timezone.utc).isoformat()}).eq(
        "stripe_event_id", stripe_event_id).eq("claim_id", claim).execute()


def release_webhook_event_claim(client: Client, stripe_event_id: str, claim: str) -> None:
    """Give the event back after a failure, so Stripe's next try begins at once instead of when the claim runs out."""
    client.table(TABLE).delete().eq("stripe_event_id", stripe_event_id).eq("claim_id", claim).execute()
