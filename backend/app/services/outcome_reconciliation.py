"""Outcome Ownership — reconcile an uncertain write against the source of record.

When a mutating call fails ambiguously (timeout or dropped connection after the
request left Gravitre), the provider may or may not have applied it. Retrying
blindly can duplicate the side effect; giving up leaves the user's objective
stuck. This module reads the provider back and decides:

* ``applied``      — the record exists / holds the requested values → do not retry;
                     record it as a verified outcome.
* ``not_applied``  — an authoritative read shows the effect is absent → safe to retry.
* ``unknown``      — the source of record could not settle it → stay blocked and
                     tell the user exactly what is unconfirmed.

The generic lookups here can confirm a matching record. An empty search or
list response cannot establish authoritative absence, and a field mismatch may
reflect provider formatting. Both observations leave the write uncertain.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Literal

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


def _node_matches(node: dict[str, Any], key: str, value: str) -> bool:
    target = value.strip().lower()
    props = node.get("properties") if isinstance(node.get("properties"), dict) else {}
    for container in (node, props):
        candidate = container.get(key)
        if isinstance(candidate, (str, int)) and str(candidate).strip().lower() == target:
            return True
    return False


def _records(payload: dict[str, Any]) -> list[dict[str, Any]] | None:
    """Use a recognized collection, not matching metadata or nested owners."""
    keys = ("results", "contacts", "companies", "deals", "items", "records", "data", "rows", "tickets")
    candidates = [payload[key] for key in keys if isinstance(payload.get(key), list)]
    if len(candidates) != 1 or not all(isinstance(row, dict) for row in candidates[0]):
        return None
    return candidates[0]


def _lookup_record_identity(row: dict[str, Any]) -> str | None:
    from app.services.entity_get_verify import _clean_id

    props = row.get("properties")
    candidates = [row.get(k) for k in ("id", "Id", "hs_object_id")]
    if isinstance(props, dict):
        candidates.append(props.get("hs_object_id"))
    ids = {_clean_id(id_) for id_ in candidates if isinstance(id_, (str, int))}
    ids.discard(None)
    return ids.pop() if len(ids) == 1 else None


def _page_is_partial(payload: dict[str, Any], row_count: int) -> bool:
    if any(payload.get(key) for key in ("has_more", "hasMore", "next_cursor", "nextPageToken", "next_page")):
        return True
    paging = payload.get("paging")
    if isinstance(paging, dict) and paging.get("next"):
        return True
    total = payload.get("total")
    return type(total) is int and total > row_count


def reconcile_uncertain_write(
    *,
    ctx: Any,
    invoke_action: str,
    args: dict[str, Any] | None,
    sealed_record_id: str | None = None,
) -> ReconciliationResult:
    """Decide whether an ambiguous write took effect. Never raises."""
    action = str(invoke_action or "").strip().lower()
    parts = action.split(".")
    if len(parts) < 3 or ctx is None:
        return ReconciliationResult("unknown", "unsupported_action_shape")
    vendor, resource, verb = parts[0], parts[1], parts[-1]
    scoped_batch = isinstance(getattr(ctx, "batch_environment_id", None), str) and bool(ctx.batch_environment_id)
    if scoped_batch and not getattr(ctx, "connector_id", None):
        return ReconciliationResult("unknown", "original_connector_missing")
    flat = _flat_args(args)
    try:
        record_id = next(
            (str(flat[k]).strip() for k in _ID_ARG_KEYS if isinstance(flat.get(k), (str, int)) and str(flat[k]).strip()),
            None,
        )
        if scoped_batch and sealed_record_id:
            if record_id and record_id != sealed_record_id:
                return ReconciliationResult("unknown", "sealed_record_identity_conflict")
            return _reconcile_by_id(ctx, vendor, resource, action, sealed_record_id, args)
        if record_id and any(v in verb for v in _IDEMPOTENT_VERBS):
            return _reconcile_by_id(ctx, vendor, resource, action, record_id, args)
        if scoped_batch:
            return ReconciliationResult("unknown", "exact_record_readback_required")
        natural = _natural_key(flat)
        if natural is None:
            return ReconciliationResult("unknown", "no_natural_key_to_search")
        return _reconcile_by_lookup(ctx, vendor, resource, natural, args)
    except Exception as exc:  # noqa: BLE001
        logger.info("reconcile_uncertain_write_failed action=%s error_type=%s", action, type(exc).__name__)
        return ReconciliationResult("unknown", f"reconcile_error:{type(exc).__name__}")


def _reconcile_by_id(
    ctx: Any,
    vendor: str,
    resource: str,
    action: str,
    record_id: str,
    args: dict[str, Any] | None,
) -> ReconciliationResult:
    from app.services.outcome_verification import VerificationEvidence, _assert_requested_fields

    read_action = next(
        (a for a in (f"{vendor}.{resource}.get", f"{vendor}.{resource}.retrieve", f"{vendor}.{resource}.read") if _registered(a)),
        None,
    )
    if not read_action:
        return ReconciliationResult("unknown", "no_read_action_for_record")
    base = VerificationEvidence(True, "entity_get", action=action, read_action=read_action, resource_id=record_id)
    checked = _assert_requested_fields(base, ctx=ctx, request_params=args)
    # Keep verification proof, not the proprietary values compared by the verifier.
    evidence = checked.as_dict()
    evidence.pop("expected", None)
    evidence.pop("observed", None)
    if checked.verified and checked.detail == "follow_up_fields_confirmed":
        return ReconciliationResult(
            "applied", "requested_values_present", record_id, read_action, evidence
        )
    if not checked.verified and checked.detail == "requested_field_differs":
        # The verifier explicitly warns that vendor formatting can differ.
        # A field mismatch is not authoritative proof that a previous write
        # did not apply; never authorize an automatic duplicate update.
        return ReconciliationResult(
            "unknown", "record_field_mismatch_not_authoritative",
            record_id, read_action, evidence,
        )
    return ReconciliationResult("unknown", "record_values_not_comparable", record_id, read_action)


def _reconcile_by_lookup(
    ctx: Any,
    vendor: str,
    resource: str,
    natural: tuple[str, str],
    args: dict[str, Any] | None,
) -> ReconciliationResult:
    from app.services.outcome_verification import _flatten_requested, _values_match
    from app.services.sealed_read_execution import invoke_compiled_read

    key, value = natural
    requested = _flatten_requested(args)
    compared = {**requested, key: value}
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
            payload = out.data if isinstance(getattr(out, "data", None), dict) else {}
            records = _records(payload)
            if records is None:
                continue
            matching = [row for row in records if _node_matches(row, key, value)]
            if not matching:
                if not records:
                    # An empty search is not authoritative absence.
                    empty_observed = True
                continue
            if _page_is_partial(payload, len(records)):
                return ReconciliationResult("unknown", "matching_page_is_partial", lookup_action=lookup)
            identities = {_lookup_record_identity(row) for row in matching}
            if None in identities or len(identities) != 1:
                return ReconciliationResult("unknown", "matching_records_ambiguous", lookup_action=lookup)
            # A natural key identifies a candidate, not proof that the desired
            # state was reached. Require one concrete row to corroborate every
            # comparable requested field. Missing fields are inconclusive.
            def confirms(row: dict[str, Any]) -> bool:
                props = row.get("properties")
                containers = (row, props) if isinstance(props, dict) else (row,)
                for field_name, expected in compared.items():
                    values = [c[field_name] for c in containers if field_name in c]
                    if not values or not all(
                        isinstance(v, (str, int, float, bool)) and _values_match(v, expected) for v in values
                    ):
                        return False
                return True

            if not all(confirms(row) for row in matching):
                return ReconciliationResult("unknown", "matching_record_postconditions_unproven", lookup_action=lookup)
            resource_id = identities.pop()
            return ReconciliationResult(
                "applied", f"found_by_{key}", resource_id, lookup,
                {
                    "verified": True, "method": "reconcile_lookup", "read_action": lookup,
                    "resource_id": resource_id, "field": key,
                },
            )
    return ReconciliationResult(
        "unknown",
        "empty_lookup_not_authoritative" if empty_observed else "lookup_inconclusive",
        None, lookups[0],
    )
