"""Provider-free Core outbox delivery for the receipt-owned Play recorder.

A synthetic run elects its writer at creation. Delivery never takes a receipt,
scope, or evidence claim from the outbox payload, and cannot run measurement or
learning. The existing independent recipe worker consumes the ACTIONED row.
"""
from __future__ import annotations

from functools import partial
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from app.core.safe_dict import safe_normalize_stored_dict

MODE_KEY = "_core_trusted_play_delivery"
MODE = "receipt-outbox-v1"
HANDLER = "core_trusted_play_receipt_fixture_v1"


def eligible(settings: Any) -> bool:
    if (getattr(settings, "app_env", None) != "test"
            or getattr(settings, "core_trusted_play_delivery_enabled", None) is not True
            or getattr(settings, "disable_connectors", None) is not True
            or getattr(settings, "domain_adaptive_learning_enabled", None) is not False
            or getattr(settings, "outcome_learning_handler_enabled", None) is not False
            or getattr(settings, "nexus_durable_core_handoff_enabled", None) is not False
            or getattr(settings, "core_partial_play_step_outcomes_enabled", None) is not False):
        return False
    try:
        origin = urlsplit(str(settings.supabase_url))
        return (origin.scheme == "http" and origin.hostname in {"127.0.0.1", "::1"}
                and origin.port is not None and not origin.username and not origin.password
                and origin.path in {"", "/"} and not origin.query and not origin.fragment)
    except (AttributeError, ValueError):
        return False


def register_trusted_play_delivery(settings: Any) -> bool:
    from app.services.domain_events import (
        EVENT_EXECUTION_OUTCOME_FINALIZED, handlers_for, register_domain_event_handler,
    )

    if not eligible(settings):
        return False
    if not any(r.name == HANDLER for r in handlers_for(EVENT_EXECUTION_OUTCOME_FINALIZED)):
        register_domain_event_handler(
            EVENT_EXECUTION_OUTCOME_FINALIZED, HANDLER, partial(deliver, settings=settings),
        )
    return True


def _identity(value: Any) -> str:
    return str(UUID(str(value)))


def deliver(client: Any, event: dict[str, Any], *, settings: Any) -> None:
    """Retry on transport/ownership errors; a duplicate returns the same sealed outcome."""
    if (event.get("aggregate_type") != "workflow_run"
            or safe_normalize_stored_dict(event, key="payload").get("status") != "completed"):
        return
    if not eligible(settings):
        raise RuntimeError("Trusted Play delivery is disabled for this worker")
    org, run = _identity(event["org_id"]), _identity(event["aggregate_id"])
    plan = client.rpc("read_core_offline_play_delivery", {"p_org": org, "p_run": run}).execute().data
    if plan is None:  # This run did not elect the fixture recorder.
        return
    if not isinstance(plan, dict) or set(plan) != {"environmentId", "receipts"}:
        raise RuntimeError("Invalid trusted Play delivery context")
    environment_id = _identity(plan["environmentId"])
    receipts = plan["receipts"]
    if not isinstance(receipts, list) or not 1 <= len(receipts) <= 64:
        raise RuntimeError("No bounded sealed receipt set for opted-in Play")
    receipt_ids = [_identity(receipt) for receipt in receipts]
    if len(set(receipt_ids)) != len(receipt_ids):
        raise RuntimeError("Duplicate receipts in trusted Play delivery")

    from app.services.nexus_trusted_outcome_recorder import prepare_trusted_play_action

    items = []
    for receipt_id in sorted(receipt_ids):
        item = prepare_trusted_play_action(client, org_id=org, receipt_id=receipt_id)
        if item is None:
            raise RuntimeError("No canonical Play recipe for the sealed receipt")
        items.append(item)
    acknowledged = client.rpc("record_core_offline_play_delivery", {
        "p_org": org, "p_run": run, "p_environment_id": environment_id, "p_items": items,
    }).execute().data
    if not isinstance(acknowledged, dict) or set(acknowledged) != set(receipt_ids):
        raise RuntimeError("Sealed Play receipt batch was not acknowledged")
    if len({_identity(outcome) for outcome in acknowledged.values()}) != len(receipt_ids):
        raise RuntimeError("Receipt batch returned duplicate outcome identities")
