"""Runtime adapter for the ``follow_up_field_assert`` verification mode.

``follow_up_entity_get`` proves an entity exists, which is real proof for a
create and no proof at all for a state change: reading ``deal 42`` back after
``deals.update_stage`` confirms deal 42 exists, not that its stage moved. Those
actions were therefore left on ``accepted_async`` rather than being wired to the
id-based adapter, which would have asserted something untrue.

This mode reads the entity back and compares the *requested* value against the
*stored* value. ``verified=True`` means the vendor is holding the value the user
asked for.

Fails honest, never silent: if the requested value cannot be determined, or the
field is absent from the read-back, the outcome stays ``accepted_async`` with a
specific reason.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

from app.services.entity_get_verify import (
    _clean_id,
    _dict_nodes,
    extract_entity_id,
    id_param_candidates,
)

logger = logging.getLogger(__name__)

_SETTLE_BACKOFF_S = (1.0, 2.0, 4.0)


@dataclass(frozen=True)
class FieldAssertResult:
    verified: bool
    effect: str  # updated | accepted_async | unknown
    detail: str
    read_action: str | None = None
    entity_id: str | None = None
    field: str | None = None
    expected: str | None = None
    observed: str | None = None
    follow_up_attempted: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "verified": self.verified,
            "effect": self.effect,
            "detail": self.detail,
            "read_action": self.read_action,
            "entity_id": self.entity_id,
            "field": self.field,
            "expected": self.expected,
            "observed": self.observed,
            "follow_up_attempted": self.follow_up_attempted,
        }


def _unverified(detail: str, **kw: Any) -> FieldAssertResult:
    return FieldAssertResult(verified=False, effect="accepted_async", detail=detail, **kw)


def _normalize(value: Any) -> str | None:
    cleaned = _clean_id(value)
    return cleaned.strip().casefold() if cleaned else None


def find_requested_value(
    params: dict[str, Any] | None, request_field: str, assert_field: str
) -> str | None:
    """The value the caller asked for, wherever the vendor wrapper put it."""
    if not isinstance(params, dict):
        return None
    names = [n for n in (request_field, assert_field) if n]
    for node in _dict_nodes(params):
        for name in names:
            found = _clean_id(node.get(name))
            if found:
                return found
    return None


def find_stored_value(payload: dict[str, Any] | None, assert_field: str) -> str | None:
    """The value the vendor is actually holding after the write."""
    if not isinstance(payload, dict) or not assert_field:
        return None
    for node in _dict_nodes(payload):
        found = _clean_id(node.get(assert_field))
        if found:
            return found
    return None


BUDGET_MOVE = ("googleads.campaigns.update_budget_split", "google_ads.campaigns.update_budget_split")


def read_moved_budgets(ctx: Any, args: dict[str, Any] | None) -> tuple[str, str, list[dict[str, Any]]]:
    """A budget move changes two campaigns, so both are read back: each must hold what it had, less or plus the amount.

    Gives the move's own ID, the action that read them, and what each should and does hold.
    """
    from decimal import Decimal

    from app.connectors.google_ads import budget_move_id
    from app.services.sealed_read_execution import invoke_compiled_read

    sent, read = args or {}, "googleads.campaigns.get"
    amount = int(Decimal(str(sent["daily_amount"])) * 1_000_000)
    compared = []
    for side, change in (("from", -amount), ("to", amount)):
        campaign, due = str(sent[f"{side}_campaign_id"]), int(str(sent[f"{side}_budget_micros"])) + change
        params = {"campaign_id": campaign, **({"connector_id": ctx.connector_id} if getattr(ctx, "connector_id", None) else {})}
        out = invoke_compiled_read(ctx, read, params)
        held = out.data if out.success and isinstance(out.data, dict) and str(out.data.get("id")) == campaign else {}
        observed = None if held.get("budget_amount_micros") is None else str(held["budget_amount_micros"])
        compared.append({"field": f"{side}_campaign_budget", "sealed": str(due), "observed": observed, "match": observed == str(due)})
    return budget_move_id(sent["from_campaign_id"], sent["to_campaign_id"], sent["from_budget_micros"], sent["to_budget_micros"], amount), read, compared


MADE_TASK = "hubspot.tasks.create"


def read_made_task(ctx: Any, args: dict[str, Any] | None, task_id: str) -> tuple[str, list[dict[str, Any]]]:
    """A task is read back by the ID HubSpot gave it, with the company it is about: another may have the same title.

    Gives the action that read it, and what each should and does hold. Nothing when it couldn't be read.
    """
    from html import unescape
    from re import sub

    from app.services.business_assessment import moment
    from app.services.sealed_read_execution import invoke_compiled_read

    sent, read, task = args or {}, "hubspot.tasks.get", None
    for wait in (*_SETTLE_BACKOFF_S, None):  # Its own calls to HubSpot are limited to one a second.
        out = invoke_compiled_read(ctx, read, {"task_id": task_id, "connector_id": ctx.connector_id})
        task = out.data.get("task") if out.success and isinstance(out.data, dict) else None
        if task or wait is None:
            break
        time.sleep(wait)
    if not isinstance(task, dict) or str(task.get("id")) != task_id:
        return read, []
    held = task.get("properties") or {}
    about = [str(c.get("id")) for c in ((task.get("associations") or {}).get("companies") or {}).get("results") or [] if isinstance(c, dict)]
    words = lambda v: " ".join(unescape(sub(r"<[^>]*>", " ", str(v or ""))).split())  # noqa: E731 - HubSpot may wrap the text in its own markup.
    same = {"subject": ("hs_task_subject", lambda v: " ".join(str(v or "").split())), "body": ("hs_task_body", words), "due_at": ("hs_timestamp", moment), "owner_id": ("hubspot_owner_id", str)}
    compared = [{"field": name, "sealed": str(sent.get(name)), "observed": None if held.get(prop) is None else str(held[prop]),
                 "match": held.get(prop) is not None and bool(told := as_(sent.get(name))) and told == as_(held[prop])} for name, (prop, as_) in same.items()]
    return read, [*compared, {"field": "company_id", "sealed": str(sent.get("company_id")), "observed": ",".join(about) or None, "match": str(sent.get("company_id")) in about}]


PLANNED_DELIVERY = "odoo.deliveries.plan_earlier"


def read_planned_delivery(ctx: Any, args: dict[str, Any] | None, delivery_id: str) -> tuple[str, list[dict[str, Any]]]:
    """The delivery that was named, read back: it must be marked urgent and planned for the date asked. Like ``read_made_task``."""
    from app.services.business_assessment import moment
    from app.services.sealed_read_execution import invoke_compiled_read

    sent, read, held = args or {}, "odoo.deliveries.get", None
    for wait in (*_SETTLE_BACKOFF_S, None):
        out = invoke_compiled_read(ctx, read, {"delivery_id": delivery_id, "connector_id": ctx.connector_id})
        held = out.data.get("delivery") if out.success and isinstance(out.data, dict) else None
        if held or wait is None:
            break
        time.sleep(wait)
    if not isinstance(held, dict) or str(held.get("id")) != delivery_id or str(sent.get("delivery_id")) != delivery_id:
        return read, []
    planned, asked = moment(held.get("scheduled_date") or None), moment(sent.get("plan_for"))
    return read, [{"field": "plan_for", "sealed": str(sent.get("plan_for")), "observed": planned.isoformat() if planned else None, "match": asked is not None and planned == asked.replace(microsecond=0)},
                  {"field": "urgent", "sealed": "1", "observed": str(held.get("priority")), "match": str(held.get("priority")) == "1"}]


# What a change gives back to find it again by, and how it is then read.
READ_BY_ITS_ID = {MADE_TASK: ("task_id", read_made_task, "created"), PLANNED_DELIVERY: ("delivery_id", read_planned_delivery, "updated")}


def verify_field_assert(
    *,
    invoke_action: str,
    result_data: dict[str, Any] | None,
    request_params: dict[str, Any] | None,
    ctx: Any = None,
    settle: bool = True,
) -> FieldAssertResult:
    """Confirm a state change by reading the field back and comparing values."""
    from app.services.write_success_verification import resolve_success_verification

    action = str(invoke_action or "").strip().lower()
    if not action:
        return _unverified("no_invoke_action")

    if action in BUDGET_MOVE:
        try:
            moved, read, compared = read_moved_budgets(ctx, request_params)
        except Exception as exc:  # noqa: BLE001
            logger.info("field_assert follow-up failed action=%s err=%s", action, type(exc).__name__)
            return _unverified("follow_up_read_failed", follow_up_attempted=True)
        done = all(one["match"] for one in compared)
        return FieldAssertResult(
            verified=done, effect="updated" if done else "unknown",
            detail="follow_up_field_assert_confirmed" if done else "field_value_mismatch" if all(one["observed"] for one in compared) else "field_absent_from_read_back",
            read_action=read, entity_id=moved, field="budget_amount_micros", follow_up_attempted=True,
            expected=", ".join(one["sealed"] for one in compared), observed=", ".join(str(one["observed"]) for one in compared))

    spec = resolve_success_verification(action)
    if spec.mode != "follow_up_field_assert":
        return _unverified("not_field_assert_mode")

    read_action = str(spec.read_action or "").strip()
    assert_field = str(spec.assert_field or "").strip()
    if not read_action or not assert_field:
        return _unverified("incomplete_field_assert_declaration", read_action=read_action or None)

    request_field = str(getattr(spec, "request_field", "") or "").strip()
    expected = find_requested_value(request_params, request_field, assert_field)
    if not expected:
        # Without the requested value there is nothing to assert against, and
        # asserting "the field has some value" would be meaningless.
        return _unverified(
            "requested_value_unavailable", read_action=read_action, field=assert_field
        )

    from app.connectors.action_catalog.tool_aliases import resolve_registry_action
    from app.services.sealed_read_execution import invoke_compiled_read
    from app.services.tool_service import list_registered_actions

    registered = set(list_registered_actions())
    if resolve_registry_action(read_action, registered) not in registered:
        return _unverified(
            "read_action_not_registered",
            read_action=read_action,
            field=assert_field,
            expected=expected,
        )

    entity_id = extract_entity_id(result_data, "id")
    if not entity_id:
        return _unverified(
            "entity_id_absent_from_write_response",
            read_action=read_action,
            field=assert_field,
            expected=expected,
        )
    if ctx is None:
        return _unverified(
            "no_tool_context",
            read_action=read_action,
            entity_id=entity_id,
            field=assert_field,
            expected=expected,
        )

    connector_id = getattr(ctx, "connector_id", None)
    attempted = False
    observed: str | None = None
    last_error: Exception | None = None

    for param_name in id_param_candidates(read_action):
        params: dict[str, Any] = {param_name: entity_id}
        if connector_id:
            params["connector_id"] = connector_id

        for attempt, delay in enumerate(_SETTLE_BACKOFF_S):
            try:
                attempted = True
                out = invoke_compiled_read(ctx, read_action, params)
                payload = out.data if isinstance(getattr(out, "data", None), dict) else {}
                if getattr(out, "success", False):
                    returned_id = extract_entity_id(payload, "id")
                    if returned_id != entity_id:
                        return _unverified(
                            f"entity_id_mismatch:{returned_id}" if returned_id else "entity_id_absent_from_read_back",
                            read_action=read_action, entity_id=entity_id, field=assert_field,
                            expected=expected, follow_up_attempted=True,
                        )
                    observed = find_stored_value(payload, assert_field)
                    if observed is not None and _normalize(observed) == _normalize(expected):
                        return FieldAssertResult(
                            verified=True,
                            effect="updated",
                            detail="follow_up_field_assert_confirmed",
                            read_action=read_action,
                            entity_id=entity_id,
                            field=assert_field,
                            expected=expected,
                            observed=observed,
                            follow_up_attempted=True,
                        )
                    if observed is not None:
                        # The vendor holds a different value — the write did not
                        # take effect as requested. Never report this as success.
                        return FieldAssertResult(
                            verified=False,
                            effect="unknown",
                            detail="field_value_mismatch",
                            read_action=read_action,
                            entity_id=entity_id,
                            field=assert_field,
                            expected=expected,
                            observed=observed,
                            follow_up_attempted=True,
                        )
            except Exception as exc:  # noqa: BLE001
                last_error = exc
            if attempt < len(_SETTLE_BACKOFF_S) - 1 and settle:
                time.sleep(delay)
            if not settle:
                break

    if last_error is not None:
        logger.info(
            "field_assert follow-up failed action=%s read=%s err=%s",
            action,
            read_action,
            last_error,
        )
        return _unverified(
            "follow_up_read_failed",
            read_action=read_action,
            entity_id=entity_id,
            field=assert_field,
            expected=expected,
            follow_up_attempted=attempted,
        )
    return _unverified(
        "field_absent_from_read_back",
        read_action=read_action,
        entity_id=entity_id,
        field=assert_field,
        expected=expected,
        follow_up_attempted=attempted,
    )
