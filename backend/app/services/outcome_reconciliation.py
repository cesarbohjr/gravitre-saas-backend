"""Outcome Ownership — reconcile an uncertain write against the source of record.

When a mutating call fails ambiguously (timeout or dropped connection after the
request left Gravitre), the provider may or may not have applied it. Retrying
blindly can duplicate the side effect; giving up leaves the user's objective
stuck. This module reads the provider back and decides:

* ``applied``      — the record exists / holds the requested values → do not retry;
                     record it as a verified outcome.
* ``not_applied``  — reserved for a provider-specific independently verified absence.
* ``unknown``      — the source of record could not settle it → stay blocked and
                     tell the user exactly what is unconfirmed.

These generic lookups can confirm a matching record. An empty search or list
response cannot establish authoritative absence; a field mismatch may reflect
provider formatting. Both leave a potentially committed write uncertain.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Literal

from app.services.approved_measurement_source import FRESHSERVICE_STATUS_WRITE

logger = logging.getLogger(__name__)

ReconciliationState = Literal["applied", "not_applied", "unknown"]

# Natural keys that identify a newly created record, most selective first.
_NATURAL_KEYS = (
    "email",
    "domain",
    "external_id",
    "externalId",
    "sku",
    "phone",
    "name",
    "title",
    "subject",
    "dealname",
)
_ID_ARG_KEYS = ("id", "record_id", "object_id", "contact_id", "company_id", "deal_id", "ticket_id", "entity_id")
_LOOKUP_VERBS = ("search", "find", "query", "list")
_QUERY_PARAM_NAMES = ("query", "q", "search")
# Re-applying these leaves the same end state, so once absence of the requested
# values is shown they may run again.
_IDEMPOTENT_VERBS = ("update", "patch", "set", "upsert", "archive", "delete", "remove", "close")


@dataclass(frozen=True)
class ReconciliationResult:
    state: ReconciliationState
    detail: str
    resource_id: str | None = None
    lookup_action: str | None = None
    evidence: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "detail": self.detail,
            "resource_id": self.resource_id,
            "lookup_action": self.lookup_action,
            "evidence": dict(self.evidence),
        }


def _flat_args(args: dict[str, Any] | None) -> dict[str, Any]:
    data = dict(args or {})
    props = data.get("properties") if isinstance(data.get("properties"), dict) else {}
    return {**props, **{k: v for k, v in data.items() if k != "properties"}}


def _natural_key(args: dict[str, Any]) -> tuple[str, str] | None:
    flat = _flat_args(args)
    for key in _NATURAL_KEYS:
        value = flat.get(key)
        if isinstance(value, (str, int)) and str(value).strip():
            return key, str(value).strip()
    return None


def _registered(action: str) -> str | None:
    from app.connectors.action_catalog.tool_aliases import resolve_registry_action
    from app.services.tool_service import list_registered_actions

    registered = set(list_registered_actions())
    resolved = resolve_registry_action(action, registered)
    return resolved if resolved in registered else None


def read_matches_recovery_source(ctx: Any, result: Any, action: str) -> bool:
    """Require the actual normalized response to identify the bound account and read."""
    expected = getattr(ctx, "connector_id", None)
    actual = getattr(result, "action", None)
    return bool(expected and actual
                and str(getattr(result, "connector_id", "") or "") == str(expected)
                and (actual == action or (_registered(actual) is not None
                                          and _registered(actual) == _registered(action))))


def _node_matches(node: dict[str, Any], key: str, value: str) -> bool:
    target = value.strip().lower()
    props = node.get("properties") if isinstance(node.get("properties"), dict) else {}
    for container in (node, props):
        candidate = container.get(key)
        if isinstance(candidate, (str, int)) and str(candidate).strip().lower() == target:
            return True
    return False


def _records(payload: dict[str, Any]) -> list[dict[str, Any]] | None:
    """The record collection of a lookup response, or None when not list-shaped."""
    for key in ("results", "contacts", "companies", "deals", "items", "records", "data", "rows", "tickets"):
        value = payload.get(key)
        if isinstance(value, list):
            return value if all(isinstance(row, dict) for row in value) else None
    return None


def reconcile_uncertain_write(
    *,
    ctx: Any,
    invoke_action: str,
    args: dict[str, Any] | None,
    confirm_sealed_values: bool = False,
    created_not_before: Any = None,
    answered: bool = False,
) -> ReconciliationResult:
    """Decide whether an ambiguous write took effect. Never raises.

    ``answered`` says the source system confirmed this very write. Without that, a Freshservice ticket that
    holds the approved status is ``unknown``: anyone could have made the same change, at any moment, and the
    ticket doesn't say which request did.

    With ``confirm_sealed_values`` (stale-run recovery settling a write from its
    bound recovery context), ``applied`` additionally requires the record read
    back by id to hold every requested value: a record found by its natural key
    is not enough, and a value the read omits or disagrees with is ``unknown``. A record found by
    natural key (a create) must also be the only match, created by the provider's own clock at or after
    ``created_not_before`` (the receipt's ``dispatch_committed_at``): several matches, an older record or
    an unreadable creation time is ``unknown`` (Core 7686358689).
    """
    action = str(invoke_action or "").strip().lower()
    if confirm_sealed_values:
        connector = getattr(ctx, "connector_id", None)
        if not connector:
            return ReconciliationResult("unknown", "no_write_connector")
        if any(str((args or {}).get(k)) != str(connector)
               for k in ("connector_id", "connectorId") if (args or {}).get(k) is not None):
            return ReconciliationResult("unknown", "write_connector_mismatch")
    from app.connectors.sdk.registry import get_public_partner_action

    if get_public_partner_action(action) is not None:
        from app.connectors.sdk.verification import verify_partner_write
        proof = verify_partner_write(action=action, ctx=ctx, request_params=args)
        # A mismatch does not authorize retry: no provider-specific proof of
        # absence or idempotency was established by the field read.
        return ReconciliationResult("applied" if proof.verified else "unknown", proof.detail or "sdk_unverified",
                                    proof.resource_id, proof.read_action, proof.as_dict())
    parts = action.split(".")
    if len(parts) < 3 or ctx is None:
        return ReconciliationResult("unknown", "unsupported_action_shape")
    vendor, resource, verb = parts[0], parts[1], parts[-1]
    flat = _flat_args(args)
    try:
        from app.services.field_assert_verify import BUDGET_MOVE, read_moved_budgets

        if action in BUDGET_MOVE:
            moved, read, compared = read_moved_budgets(ctx, args)
            done = all(one["match"] for one in compared)
            return ReconciliationResult("applied" if done else "unknown", "requested_values_present" if done else "record_field_mismatch_not_authoritative",
                                        moved, read, {"verified": done, "read_action": read, "resource_id": moved, "compared": compared})
        from app.services.field_assert_verify import PLANNED_DELIVERY, read_planned_delivery

        if action == PLANNED_DELIVERY:
            named = str(flat.get("delivery_id") or "")
            read, compared = read_planned_delivery(ctx, args, named)
            done = bool(compared) and all(one["match"] for one in compared)
            return ReconciliationResult("applied" if done else "unknown", "requested_values_present" if done else "record_field_mismatch_not_authoritative",
                                        named, read, {"verified": done, "read_action": read, "resource_id": named, "compared": compared})
        # The record's own name for its ID first: Salesforce's lead_id, account_id and opportunity_id aren't among the shared ones.
        from app.services.entity_get_verify import id_param_candidates

        own = [name for name in id_param_candidates(f"{vendor}.{resource}.get") if name != "id"]
        record_id = next(
            (str(flat[k]).strip() for k in (*own, *_ID_ARG_KEYS) if isinstance(flat.get(k), (str, int)) and str(flat[k]).strip()),
            None,
        )
        idempotent = any(v in verb for v in _IDEMPOTENT_VERBS)
        if record_id and idempotent:
            found = _reconcile_by_id(ctx, vendor, resource, action, record_id, args,
                                     require_all=confirm_sealed_values)
            if found.state == "applied" and action == FRESHSERVICE_STATUS_WRITE and not answered:
                why = "change_not_attributable"
                return replace(found, state="unknown", detail=why,
                               evidence={**found.evidence, "verified": False, "detail": why})
            return found
        natural = _natural_key(flat)
        if natural is None:
            return ReconciliationResult("unknown", "no_natural_key_to_search")
        # The created-at floor proves a create made this record; an idempotent verb (an upsert by natural key)
        # may rightly settle on a record that existed before the dispatch, so only uniqueness applies to it.
        contact = flat.get("contact_id") or flat.get("contactId")
        if confirm_sealed_values and action == "hubspot.deals.create" and contact:
            found = _lookup_contact_bound_hubspot_create(ctx, natural, contact, created_not_before)
        else:
            found = _reconcile_by_lookup(ctx, vendor, resource, natural, strict=confirm_sealed_values,
                                         created_not_before=created_not_before, require_created_floor=not idempotent)
        if not confirm_sealed_values or found.state != "applied":
            return found
        if not found.resource_id:
            return ReconciliationResult("unknown", "sealed_values_unconfirmed:no_record_id",
                                        None, found.lookup_action, found.evidence)
        by_id = _reconcile_by_id(ctx, vendor, resource, action, found.resource_id, args, require_all=True)
        if by_id.state == "applied":
            return by_id
        return ReconciliationResult("unknown", f"sealed_values_unconfirmed:{by_id.detail}",
                                    found.resource_id, by_id.lookup_action or found.lookup_action,
                                    by_id.evidence or found.evidence)
    except Exception as exc:  # noqa: BLE001
        logger.info("reconcile_uncertain_write_failed action=%s err=%s", action, exc)
        return ReconciliationResult("unknown", f"reconcile_error:{type(exc).__name__}")


def _reconcile_by_id(
    ctx: Any,
    vendor: str,
    resource: str,
    action: str,
    record_id: str,
    args: dict[str, Any] | None,
    *,
    require_all: bool = False,
) -> ReconciliationResult:
    from app.services.outcome_verification import VerificationEvidence, _assert_requested_fields

    read_action = next(
        (a for a in (f"{vendor}.{resource}.get", f"{vendor}.{resource}.retrieve", f"{vendor}.{resource}.read") if _registered(a)),
        None,
    )
    if not read_action:
        return ReconciliationResult("unknown", "no_read_action_for_record")
    base = VerificationEvidence(True, "entity_get", action=action, read_action=read_action, resource_id=record_id)
    checked = _assert_requested_fields(base, ctx=ctx, request_params=args, require_all=require_all)
    if checked.verified and checked.detail == "follow_up_fields_confirmed":
        return ReconciliationResult(
            "applied", "requested_values_present", record_id, read_action, checked.as_dict()
        )
    if not checked.verified and checked.detail == "requested_field_differs":
        # A formatting or state mismatch is not authoritative absence. Neither
        # ordinary recovery nor sealed readback may authorize another dispatch.
        return ReconciliationResult(
            "unknown", "record_field_mismatch_not_authoritative",
            record_id, read_action, checked.as_dict(),
        )
    reason = checked.detail or ""
    if (not reason.startswith("postcondition_read_refused:")
            and reason not in {"requested_field_unobserved", "entity_id_mismatch:readback"}):
        reason = "record_values_not_comparable"
    return ReconciliationResult("unknown", reason, record_id, read_action, checked.as_dict())


def _created_at(node: dict[str, Any]) -> datetime | None:
    """The provider's own creation time of a record, or None when absent or unreadable."""
    props = node.get("properties") if isinstance(node.get("properties"), dict) else {}
    for value in (node.get("createdAt"), node.get("created_at"), props.get("createdate"), props.get("hs_createdate")):
        if value in (None, ""):
            continue
        text = str(value).strip()
        try:
            if text.isdigit():
                return datetime.fromtimestamp(int(text) / 1000, tz=UTC)
            parsed = datetime.fromisoformat(text)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
        except (ValueError, OverflowError, OSError):
            return None
    return None


def _as_time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if value in (None, ""):
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _lookup_contact_bound_hubspot_create(
    ctx: Any, natural: tuple[str, str], contact: Any, created_not_before: Any,
) -> ReconciliationResult:
    """Use the provider's exact title/contact lookup, never its generic list or keyword search."""
    from app.services.sealed_read_execution import invoke_compiled_read

    lookup = "hubspot.deals.search"
    connector = getattr(ctx, "connector_id", None)
    title_key, title = natural
    contact_id = str(contact)
    if title_key != "dealname" or not connector or not (contact_id.isascii() and contact_id.isdecimal()):
        return ReconciliationResult("unknown", "contact_bound_search_unavailable", lookup_action=lookup)
    out = invoke_compiled_read(ctx, lookup, {
        "connector_id": connector,
        "filter_groups": [{"filters": [
            {"propertyName": "dealname", "operator": "EQ", "value": title},
            {"propertyName": "associations.contact", "operator": "EQ", "value": contact_id},
        ]}],
        "properties": ["dealname", "createdate"],
        "limit": 2,
    })
    payload = out.data if getattr(out, "success", False) and isinstance(getattr(out, "data", None), dict) else None
    if payload is None or not read_matches_recovery_source(ctx, out, lookup):
        return ReconciliationResult("unknown", "contact_bound_search_unavailable", lookup_action=lookup)
    result = _strict_lookup_match(payload, title_key, title, lookup, created_not_before)
    # Absence is not proof of a failed write: the provider search index can lag.
    if result is None or result.state == "not_applied":
        return ReconciliationResult("unknown", "contact_bound_search_not_proven", lookup_action=lookup)
    return result


def _reconcile_by_lookup(
    ctx: Any,
    vendor: str,
    resource: str,
    natural: tuple[str, str],
    *,
    strict: bool = False,
    created_not_before: Any = None,
    require_created_floor: bool = True,
) -> ReconciliationResult:
    from app.services.entity_get_verify import _dict_nodes, extract_entity_id
    from app.services.sealed_read_execution import invoke_compiled_read

    key, value = natural
    connector_id = getattr(ctx, "connector_id", None)
    lookups = [a for a in (f"{vendor}.{resource}.{verb}" for verb in _LOOKUP_VERBS) if _registered(a)]
    if not lookups:
        return ReconciliationResult("unknown", "no_lookup_action")
    empty_observed = False
    for lookup in lookups:
        param_sets: list[dict[str, Any]] = [{key: value}] + [{name: value} for name in _QUERY_PARAM_NAMES]
        for params in param_sets:
            if connector_id:
                params = {**params, "connector_id": connector_id}
            out = invoke_compiled_read(ctx, lookup, params)
            if not getattr(out, "success", False):
                continue
            if strict and not read_matches_recovery_source(ctx, out, lookup):
                return ReconciliationResult("unknown", "lookup_source_mismatch", lookup_action=lookup)
            payload = out.data if isinstance(getattr(out, "data", None), dict) else {}
            # Empty generic results are never negative evidence, including when
            # sealed readback requests uniqueness/creation-time proof. Try other
            # supported variants for positive evidence instead.
            records = _records(payload)
            if records is not None and not records:
                empty_observed = True
                continue
            if strict:
                strict_result = _strict_lookup_match(payload, key, value, lookup, created_not_before,
                                                     require_created_floor=require_created_floor)
                if strict_result is not None:
                    return strict_result
                continue
            for node in _dict_nodes(payload):
                if _node_matches(node, key, value):
                    resource_id = extract_entity_id(node)
                    return ReconciliationResult(
                        "applied",
                        f"found_by_{key}",
                        resource_id,
                        lookup,
                        {
                            "verified": True,
                            "method": "reconcile_lookup",
                            "read_action": lookup,
                            "resource_id": resource_id,
                            "field": key,
                            "expected": value,
                            "observed": value,
                        },
                    )
    return ReconciliationResult(
        "unknown",
        "empty_lookup_not_authoritative" if empty_observed else "lookup_inconclusive",
        None, lookups[0],
    )


def _strict_lookup_match(payload: dict[str, Any], key: str, value: str, lookup: str,
                         created_not_before: Any, *, require_created_floor: bool = True) -> ReconciliationResult | None:
    """Confirm-mode lookup (a write settled from its sealed values): the natural key must name exactly one
    record; for a create (``require_created_floor``) it must also be created at or after the dispatch commit.
    None when this read is not list-shaped (try the next)."""
    from app.services.entity_get_verify import extract_entity_id

    records = _records(payload)
    if records is None:
        return None
    if any(not _node_matches(node, key, value) for node in records):
        return None  # this read was not filtered by the key: it proves neither uniqueness nor absence
    paging = payload.get("paging") if isinstance(payload.get("paging"), dict) else {}
    total = payload.get("total")
    if paging.get("next") or any(payload.get(k) for k in ("truncated", "has_more", "hasMore", "next", "next_cursor", "nextPageToken")) or (
        type(total) is int and total > len(records)
    ):
        return ReconciliationResult("unknown", "lookup_incomplete", None, lookup, {"field": key})
    matches = {}
    for node in records:
        if _node_matches(node, key, value):
            rid = extract_entity_id(node)
            match_key = str(rid) if rid else f"_anon{len(matches)}"
            if match_key in matches and matches[match_key] != node:
                return ReconciliationResult("unknown", "conflicting_lookup_record", None, lookup)
            matches[match_key] = node
    if not matches:
        return ReconciliationResult("unknown", "empty_lookup_not_authoritative", None, lookup,
                                    {"verified": False, "method": "reconcile_lookup", "read_action": lookup,
                                     "field": key, "expected": value})
    if len(matches) != 1:
        return ReconciliationResult("unknown", "natural_key_not_unique", None, lookup,
                                    {"matches": len(matches), "field": key})
    rid, node = next(iter(matches.items()))
    if not require_created_floor:
        return ReconciliationResult("applied", f"found_by_{key}", None if rid.startswith("_anon") else rid, lookup,
                                    {"verified": True, "method": "reconcile_lookup", "read_action": lookup,
                                     "resource_id": None if rid.startswith("_anon") else rid, "field": key,
                                     "expected": value, "observed": value})
    floor, created = _as_time(created_not_before), _created_at(node)
    if floor is None or created is None:
        return ReconciliationResult("unknown", "creation_time_unreadable", None, lookup, {"field": key})
    if created < floor:
        return ReconciliationResult("unknown", "record_predates_dispatch", None, lookup,
                                    {"created_at": created.isoformat(), "dispatch_committed_at": floor.isoformat()})
    return ReconciliationResult("applied", f"found_by_{key}", None if rid.startswith("_anon") else rid, lookup,
                                {"verified": True, "method": "reconcile_lookup", "read_action": lookup,
                                 "resource_id": None if rid.startswith("_anon") else rid, "field": key,
                                 "expected": value, "observed": value, "created_at": created.isoformat()})

