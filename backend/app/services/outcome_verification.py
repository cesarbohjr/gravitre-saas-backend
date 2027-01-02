"""Outcome Ownership — one verification vocabulary for every completion decision.

Gravitre already proves writes against the source of record
(``write_success_verification`` → entity_get / field_assert / membership). This
module is the single place that:

* decides whether an action is consequential (a write per the ActionSpec catalog),
* runs the declared source-of-record check synchronously when a caller needs the
  proof before it can truthfully report (workflows, orchestration steps), and
* reads verification evidence back out of observations, step outputs, run
  metadata and agent results.

Readers never trust a bare ``verified: true``. Evidence counts only when it names
the verifier that produced it (``method`` / ``kind`` / ``read_action``), so a
provider payload or a model-authored dict cannot upgrade an outcome to complete.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field as dc_field, replace
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Iterable

logger = logging.getLogger(__name__)

# Keys a real verifier stamps. At least one must be present next to verified=True.
_VERIFIER_KEYS = ("method", "kind", "read_action", "mode")

# Workflow step types whose execution changes something outside Gravitre.
MUTATING_STEP_TYPES = frozenset({"email_send", "slack_post_message", "webhook_post"})
# Step types that delegate to another runtime whose effects need their own proof.
DELEGATING_STEP_TYPES = frozenset({"agent", "council"})


@dataclass(frozen=True)
class VerificationEvidence:
    """Structured source-of-record evidence for one consequential action."""

    verified: bool
    method: str
    action: str | None = None
    read_action: str | None = None
    resource_id: str | None = None
    field: str | None = None
    expected: str | None = None
    observed: str | None = None
    effect: str | None = None
    detail: str | None = None
    follow_up_attempted: bool = False
    verified_at: str = dc_field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    # Per-field read-back comparisons ({field, sealed, observed, match}), recorded in require_all mode.
    compared: tuple[dict[str, Any], ...] = ()
    # When the source system says the record last changed, as read back.
    record_updated_at: str | None = None

    @property
    def mismatch(self) -> bool:
        detail = str(self.detail or "").lower()
        return detail.startswith("entity_id_mismatch") or detail == "field_value_mismatch"

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "verified": self.verified,
            "method": self.method,
            "verified_at": self.verified_at,
            "follow_up_attempted": self.follow_up_attempted,
        }
        for key in ("action", "read_action", "resource_id", "field", "expected", "observed", "effect", "detail", "record_updated_at"):
            value = getattr(self, key)
            if value not in (None, ""):
                out[key] = value
        if self.resource_id:
            out.setdefault("entity_id", self.resource_id)
        if self.compared:
            out["compared"] = [dict(c) for c in self.compared]
        return out


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------


def is_write_action(invoke_action: str | None) -> bool:
    """Catalog-driven classification, including registrations after cache warmup."""
    from app.connectors.sdk.registry import get_public_partner_action, partner_registry_revision

    action = str(invoke_action or "").strip().lower()
    partner = get_public_partner_action(action)
    if partner is not None:
        return bool(partner.requires_approval)
    return _cached_write_classification(action, partner_registry_revision())


@lru_cache(maxsize=4096)
def _cached_write_classification(action: str, partner_revision: int) -> bool:
    if not action:
        return False
    try:
        from app.services.catalog_write_authority import invoke_action_requires_write_approval

        return bool(invoke_action_requires_write_approval(action))
    except Exception:  # noqa: BLE001 — classification must not break execution
        from app.services.connector_outcome_effects import is_mutating_action

        return is_mutating_action(action)


def step_action(step: dict[str, Any] | None) -> str:
    """Invoke action recorded on a workflow step row or config."""
    row = step if isinstance(step, dict) else {}
    for container in (row, row.get("config"), row.get("output_snapshot"), row.get("input_snapshot")):
        if not isinstance(container, dict):
            continue
        nested_cfg = container.get("config") if isinstance(container.get("config"), dict) else {}
        for key in ("invoke_action", "action", "tool_action"):
            value = container.get(key) or nested_cfg.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def step_is_consequential(step_type: str | None, action: str | None = None) -> bool:
    """True when a workflow step's success claims an external effect."""
    kind = str(step_type or "").strip().lower()
    if kind in MUTATING_STEP_TYPES or kind in DELEGATING_STEP_TYPES:
        return True
    if kind == "invoke_tool":
        return is_write_action(action)
    return False


# ---------------------------------------------------------------------------
# Reading evidence
# ---------------------------------------------------------------------------


def _evidence_dict(obj: Any) -> dict[str, Any] | None:
    if not isinstance(obj, dict):
        return None
    nested = obj.get("verification")
    if isinstance(nested, dict):
        return nested
    return None


def evidence_is_verified(obj: Any) -> bool:
    """The single reader: positive, attributable source-of-record proof only.

    Accepts either a verification record itself or a container carrying one under
    ``verification``. A bare boolean (or a provider body that happens to contain a
    ``verified`` key) is never enough.
    """
    if not isinstance(obj, dict):
        return False
    candidates = []
    nested = _evidence_dict(obj)
    if nested is not None:
        candidates.append(nested)
    if any(k in obj for k in _VERIFIER_KEYS):
        candidates.append(obj)
    for record in candidates:
        if record.get("verified") is True and any(record.get(k) for k in _VERIFIER_KEYS):
            return True
    return False


def evidence_from(obj: Any) -> dict[str, Any] | None:
    if not isinstance(obj, dict):
        return None
    nested = _evidence_dict(obj)
    if nested is not None:
        return nested
    if any(k in obj for k in _VERIFIER_KEYS):
        return obj
    return None


def evidence_is_mismatch(obj: Any) -> bool:
    record = evidence_from(obj) or {}
    detail = str(record.get("detail") or "").lower()
    return detail.startswith("entity_id_mismatch") or detail == "field_value_mismatch"


# ---------------------------------------------------------------------------
# Producing evidence
# ---------------------------------------------------------------------------


def verify_write_now(
    *,
    invoke_action: str,
    result_data: dict[str, Any] | None,
    request_params: dict[str, Any] | None = None,
    ctx: Any = None,
    client: Any = None,
    org_id: str | None = None,
    settings: Any = None,
    environment_name: str = "production",
    settle: bool = True,
) -> VerificationEvidence:
    """Run the declared source-of-record check for one write, synchronously.

    Never raises. ``verified`` is True only when the provider read returned the
    written entity / requested value / membership.
    """
    action = str(invoke_action or "").strip().lower()
    if not action:
        return VerificationEvidence(False, "none", detail="no_invoke_action")
    from app.connectors.sdk.registry import get_public_partner_action

    if get_public_partner_action(action) is not None:
        from app.connectors.sdk.verification import verify_partner_write
        # A workflow supplies its own authoritative scope independently of the
        # tool context. A valid account in a different workspace cannot prove
        # this workflow's mutation, even if it has the same provider record ID.
        if org_id and (getattr(ctx, "org_id", None) != org_id
                       or getattr(ctx, "environment_name", None) != environment_name):
            return VerificationEvidence(False, "sdk_field_assert", action=action,
                                        detail="sdk_verification_scope_mismatch", effect="accepted_async")
        return verify_partner_write(action=action, ctx=ctx, request_params=request_params, result_data=result_data)
    try:
        from app.services.collection_population_verify import (
            is_population_write_action,
            verify_collection_population,
        )
        from app.services.write_success_verification import resolve_success_verification

        if is_population_write_action(action):
            pop = verify_collection_population(
                invoke_action=action,
                result_data=result_data,
                client=client,
                org_id=org_id,
                settings=settings,
                environment_name=environment_name,
                ctx=ctx,
            )
            return VerificationEvidence(
                verified=bool(pop.verified),
                method="membership",
                action=action,
                effect=getattr(pop, "effect", None),
                detail=getattr(pop, "detail", None),
                observed=(
                    str(pop.membership_count) if getattr(pop, "membership_count", None) is not None else None
                ),
                follow_up_attempted=bool(getattr(pop, "follow_up_attempted", False)),
            )
        spec = resolve_success_verification(action)
        if spec.mode == "follow_up_field_assert":
            from app.services.field_assert_verify import verify_field_assert

            fa = verify_field_assert(
                invoke_action=action,
                result_data=result_data,
                request_params=request_params,
                ctx=ctx,
                settle=settle,
            )
            return VerificationEvidence(
                verified=bool(fa.verified),
                method="field_assert",
                action=action,
                read_action=getattr(fa, "read_action", None),
                resource_id=getattr(fa, "entity_id", None),
                field=getattr(fa, "field", None),
                expected=getattr(fa, "expected", None),
                observed=getattr(fa, "observed", None),
                effect=getattr(fa, "effect", None),
                detail=getattr(fa, "detail", None),
                follow_up_attempted=bool(getattr(fa, "follow_up_attempted", False)),
            )
        if spec.mode == "follow_up_entity_get":
            from app.services.entity_get_verify import verify_entity_get

            eg = verify_entity_get(
                invoke_action=action, result_data=result_data, ctx=ctx, settle=settle
            )
            evidence = VerificationEvidence(
                verified=bool(eg.verified),
                method="entity_get",
                action=action,
                read_action=eg.read_action,
                resource_id=eg.entity_id,
                effect=eg.effect,
                detail=eg.detail,
                follow_up_attempted=bool(eg.follow_up_attempted),
            )
            if evidence.verified:
                # Existence is proven; for updates, also prove the requested
                # values landed when the request names comparable fields.
                return _assert_requested_fields(evidence, ctx=ctx, request_params=request_params)
            return evidence
        receipt = _send_receipt(action, result_data)
        if receipt is not None:
            return receipt
        return VerificationEvidence(
            False,
            "none",
            action=action,
            detail="no_source_of_record_check_declared",
        )
    except Exception as exc:  # noqa: BLE001
        logger.info("verify_write_now_failed action=%s err=%s", action, exc)
        return VerificationEvidence(False, "error", action=action, detail=f"verifier_error:{type(exc).__name__}")


# Message sends are synchronous creates in the provider's own store: the message
# id / timestamp the provider returns *is* the record. Async job submissions
# (202 + job id) are not sends and never match these verbs.
_SEND_VERBS = ("send", "post_message", "reply", "forward", "post")
_RECEIPT_KEYS = ("message_id", "messageId", "ts", "id", "threadId", "thread_id")


def _send_receipt(action: str, result_data: dict[str, Any] | None) -> VerificationEvidence | None:
    verb = action.rsplit(".", 1)[-1]
    if not any(verb == v or verb.startswith(f"{v}_") or verb.endswith(f"_{v}") for v in _SEND_VERBS):
        return None
    if action.startswith(("webhook.", "http.")):
        return None  # an arbitrary endpoint's 2xx is not a provider record
    data = result_data if isinstance(result_data, dict) else {}
    nested = data.get("data") if isinstance(data.get("data"), dict) else {}
    if data.get("ok") is False or str(data.get("status") or "").lower() in {"queued", "accepted", "pending"}:
        return None
    for container in (data, nested):
        for key in _RECEIPT_KEYS:
            value = container.get(key)
            if isinstance(value, (str, int)) and str(value).strip():
                return VerificationEvidence(
                    True,
                    "provider_receipt",
                    action=action,
                    resource_id=str(value).strip(),
                    field=key,
                    detail="provider_returned_message_record",
                )
    return None


_SKIP_ASSERT_KEYS = frozenset(
    {
        "id", "connector_id", "object_id", "contact_id", "company_id", "deal_id", "ticket_id",
        "list_id", "record_id", "entity_id", "properties", "fields", "associations", "upstream_outputs",
        "intent_text", "prompt", "config", "metadata", "idempotency_key",
    }
)


# These reads return only some fields unless they're asked for more by name.
_READ_TAKES_FIELD_NAMES = {"hubspot.contacts.get": "properties", "hubspot.deals.get": "properties", "hubspot.tickets.get": "properties"}
# These return every field the connection can see, and take a field's name in any case.
_READ_RETURNS_EVERY_FIELD = frozenset({"salesforce.leads.get", "salesforce.accounts.get", "salesforce.opportunities.get"})


def _record_fields_sent(params: dict[str, Any] | None) -> dict[str, Any]:
    """The record's own fields a write named, under either name connectors use for them."""
    data = params if isinstance(params, dict) else {}
    return {key: value for holder in ("properties", "fields") if isinstance(data.get(holder), dict)
            for key, value in data[holder].items()}


def _stored_field(payload: Any, name: str, *, any_case: bool = False) -> Any:
    """The value the app holds for one field, a no or a zero included."""
    from app.services.entity_get_verify import _dict_nodes

    for node in _dict_nodes(payload):
        value = next((v for k, v in node.items() if str(k).lower() == name.lower()), None) if any_case else node.get(name)
        if value is not None and not isinstance(value, (dict, list)):
            return value
    return None


def _field_as_given(payload: Any, name: str, *, any_case: bool = False) -> tuple[bool, Any]:
    """Whether the read gave this field at all, and what was in it."""
    from app.services.entity_get_verify import _dict_nodes

    for node in _dict_nodes(payload):
        for key, value in node.items():
            if str(key).lower() == name.lower() if any_case else key == name:
                return True, value
    return False, None


def _flatten_requested(params: dict[str, Any] | None) -> dict[str, str]:
    from app.services.gate_write_seal import ROUTING_KEYS

    out: dict[str, str] = {}
    data = params if isinstance(params, dict) else {}
    props = _record_fields_sent(data)
    # The gate fingerprint never seals routing metadata as a changed value.
    # A provider property with the same spelling is still part of the write.
    payload = {key: value for key, value in data.items() if key not in ROUTING_KEYS}
    for source in (payload, props):
        for key, value in source.items():
            if key in _SKIP_ASSERT_KEYS or key.startswith("_"):
                continue
            if isinstance(value, (str, int, float, bool)) and str(value).strip():
                out[str(key)] = str(value).strip()
    return out


def _values_match(observed: Any, expected: str) -> bool:
    left = str(observed).strip().lower()
    right = str(expected).strip().lower()
    if left == right:
        return True
    try:
        return float(left) == float(right)
    except ValueError:
        return False


def _updated_at(payload: dict[str, Any]) -> str | None:
    from app.services.field_assert_verify import find_stored_value

    value = find_stored_value(payload, "updated_at")
    return value if isinstance(value, str) else None


def _assert_requested_fields(
    evidence: VerificationEvidence,
    *,
    ctx: Any,
    request_params: dict[str, Any] | None,
    require_all: bool = False,
) -> VerificationEvidence:
    """Upgrade entity existence to postcondition proof by comparing requested fields.

    Uses the same declared sibling GET. Fields the read does not return are not
    held against the write (many vendors omit unrequested properties), but any
    returned field that disagrees with the request is a mismatch. With
    ``require_all`` (stale-run recovery settling a sealed write), every requested
    field must be returned and equal: a field the read omits leaves the outcome
    unproven (``requested_field_unobserved``) instead of confirmed.
    """
    from app.services.record_fields import cleared

    emptied = cleared(request_params)
    requested = {**_flatten_requested(request_params), **dict.fromkeys(emptied, "")}
    if evidence.read_action and evidence.resource_id:
        # Which record it is isn't a value it holds. Finding the record by its ID says nothing about the change, least of all for a delete.
        from app.services.entity_get_verify import id_param_candidates

        named_by = {name for name in id_param_candidates(evidence.read_action) if requested.get(name) == str(evidence.resource_id)}
        requested = {key: value for key, value in requested.items() if key not in named_by}
    # This sealed field is opaque text. Neither a nested echo nor a normalized
    # (case-folded, trimmed or numeric) value establishes that the edit landed.
    next_step = None
    if (require_all and evidence.action == "hubspot.deals.update"
            and evidence.read_action == "hubspot.deals.get"
            and isinstance(request_params, dict) and not emptied
            and isinstance(request_params.get("properties"), dict)
            and "hs_next_step" in request_params["properties"]):
        fields = request_params["properties"]
        next_step = fields["hs_next_step"]
        if (set(fields) != {"hs_next_step"} or not isinstance(next_step, str) or not next_step.strip()
                or set(request_params) - {"connector_id", "deal_id", "properties",
                                          "_capability_resolved_from", "_capability_resolved_vendor"}
                or request_params.get("_capability_resolved_from", "crm.deal.update") != "crm.deal.update"
                or request_params.get("_capability_resolved_vendor", "hubspot") != "hubspot"
                or not isinstance(evidence.resource_id, str) or not evidence.resource_id.isascii()
                or not evidence.resource_id.isdigit() or evidence.resource_id.startswith("0")
                or request_params.get("deal_id") != evidence.resource_id
                or request_params.get("connector_id") != getattr(ctx, "connector_id", None)
                or not getattr(ctx, "connector_id", None)):
            return replace(evidence, verified=False, detail="invalid_next_step_binding")
        requested = {"hs_next_step": next_step}
    # Only this provider create treats contact_id as a postcondition, not
    # a routing ID. Use separately returned association evidence, not echoed args.
    hubspot_create = (require_all and evidence.action == "hubspot.deals.create"
                      and evidence.read_action == "hubspot.deals.get")
    contact = None
    if hubspot_create and isinstance(request_params, dict):
        contact = request_params.get("contact_id") or request_params.get("contactId")
        requested.pop("contactId", None)
        if contact is not None:
            requested["contact_id"] = str(contact)
    if not requested or not evidence.read_action or not evidence.resource_id or ctx is None:
        return evidence
    sent = {**_record_fields_sent(request_params), **dict.fromkeys(emptied, "")}
    refused_code = "unavailable"
    allowed_codes = frozenset({
        "ACTION_UNAVAILABLE", "INVALID_PARAMETERS", "PERMISSION_BLOCKED", "PREFLIGHT_REQUIRED",
        "PREFLIGHT_STALE", "CAPABILITY_UNRESOLVED", "VALIDATION_ERROR", "AUTH_REQUIRED",
        "CONNECTOR_NOT_FOUND", "CONNECTOR_NOT_READY", "RATE_LIMITED", "NOT_FOUND",
        "PROVIDER_ERROR", "TOOL_NOT_FOUND",
    })
    try:
        from app.services.entity_get_verify import id_param_candidates
        from app.services.field_assert_verify import find_stored_value
        from app.services.sealed_read_execution import invoke_compiled_read

        connector_id = getattr(ctx, "connector_id", None)
        for param_name in (["deal_id"] if next_step is not None else id_param_candidates(evidence.read_action)):
            params: dict[str, Any] = {param_name: evidence.resource_id}
            if connector_id:
                params["connector_id"] = connector_id
            # Ordinary completion also needs the sealed text, which the default GET omits.
            if next_step is not None and (
                getattr(ctx, "step_id", None) != "stale_run_reconcile"
                or getattr(ctx, "expected_measurement_source", None)
            ):
                params["properties"] = ["hs_next_step"]
            named = [key for key in sent if key in requested]
            by_name = _READ_TAKES_FIELD_NAMES.get(evidence.read_action) if named and next_step is None else None
            if by_name:
                params[by_name] = sorted(named)
            every_field = evidence.read_action in _READ_RETURNS_EVERY_FIELD
            if hubspot_create:
                params["properties"] = sorted(k for k in requested if k != "contact_id")
                params["include_evidence"] = contact is not None
            out = invoke_compiled_read(ctx, evidence.read_action, params)
            if not getattr(out, "success", False):
                code = str(getattr(out, "error_code", "") or "").upper()
                if code in allowed_codes:
                    refused_code = code
                continue
            payload = out.data if isinstance(getattr(out, "data", None), dict) else {}
            if require_all:
                from app.services.entity_get_verify import read_confirms_entity_id
                from app.services.outcome_reconciliation import read_matches_recovery_source

                if not read_matches_recovery_source(ctx, out, evidence.read_action):
                    return VerificationEvidence(
                        False, "entity_get+field_assert", action=evidence.action,
                        read_action=evidence.read_action, resource_id=evidence.resource_id,
                        detail="readback_source_mismatch", follow_up_attempted=True,
                    )

                if next_step is not None:
                    deal = payload.get("deal")
                    if (out.action != evidence.read_action or not isinstance(deal, dict)
                            or deal.get("id") != evidence.resource_id):
                        return replace(evidence, verified=False, detail="entity_id_mismatch:readback",
                                       follow_up_attempted=True)
                elif not read_confirms_entity_id(payload, evidence.resource_id):
                    # A read that does not return the approved record proves nothing about it.
                    return VerificationEvidence(
                        verified=False,
                        method="entity_get+field_assert",
                        action=evidence.action,
                        read_action=evidence.read_action,
                        resource_id=evidence.resource_id,
                        effect=evidence.effect,
                        detail="entity_id_mismatch:readback",
                        follow_up_attempted=True,
                    )
            compared: list[str] = []
            trail: list[dict[str, Any]] = []
            field_list: dict[str, Any] = {}
            for key, expected in requested.items():
                if key in emptied:
                    # Only a read that gives the field, with nothing in it, shows it was emptied.
                    given, held = _field_as_given(payload, key, any_case=every_field)
                    done = given and held in (None, "")
                    if require_all:
                        trail.append({"field": key, "sealed": "", "observed": None if held is None else str(held), "match": done})
                    if not done:
                        return replace(evidence, verified=False, method="entity_get+field_assert", field=key, expected="",
                                       observed=None if held is None else str(held), follow_up_attempted=True, compared=tuple(trail),
                                       detail="requested_field_differs" if given else "requested_field_unobserved")
                    compared.append(key)
                    continue
                if next_step is not None:
                    properties = deal.get("properties")
                    observed = properties.get(key) if isinstance(properties, dict) else None
                elif hubspot_create and key == "contact_id":
                    observed_evidence = payload.get("evidence")
                    ids = observed_evidence.get("associated_contact_ids") if isinstance(observed_evidence, dict) else None
                    same_record = (isinstance(observed_evidence, dict)
                                   and observed_evidence.get("system") == "hubspot"
                                   and observed_evidence.get("record_type") == "deal"
                                   and observed_evidence.get("record_id") == evidence.resource_id)
                    observed = (expected if same_record and isinstance(ids, list)
                                and len(ids) == 1 and str(ids[0]) == expected else None)
                elif (by_name or every_field) and key in sent:
                    observed = _stored_field(payload, key, any_case=every_field)
                else:
                    observed = find_stored_value(payload, key)
                match = (isinstance(observed, str) and observed == next_step if next_step is not None
                         else observed is not None and _values_match(observed, expected))
                if not match and observed is not None and next_step is None and (by_name or every_field) and key in sent:
                    from app.services.record_fields import same_value

                    match = same_value(ctx, str(evidence.action), key, sent[key], observed, field_list)
                if require_all:
                    trail.append({"field": key, "sealed": expected,
                                  "observed": None if observed is None else str(observed),
                                  "match": match})
                if observed is None:
                    if require_all or ((by_name or every_field) and key in sent):  # The read would have returned it, so its absence says something.
                        return VerificationEvidence(
                            verified=False,
                            method="entity_get+field_assert",
                            action=evidence.action,
                            read_action=evidence.read_action,
                            resource_id=evidence.resource_id,
                            field=key,
                            expected=expected,
                            effect=evidence.effect,
                            detail="requested_field_unobserved",
                            follow_up_attempted=True,
                            compared=tuple(trail),
                        )
                    continue
                if not match:
                    # Not a declared assert field, so vendor formatting (phone,
                    # enum labels vs ids) could differ legitimately: report the
                    # outcome as unproven rather than failed.
                    return VerificationEvidence(
                        verified=False,
                        method="entity_get+field_assert",
                        action=evidence.action,
                        read_action=evidence.read_action,
                        resource_id=evidence.resource_id,
                        field=key,
                        expected=expected,
                        observed=str(observed),
                        effect=evidence.effect,
                        detail="requested_field_differs",
                        follow_up_attempted=True,
                        compared=tuple(trail),
                    )
                compared.append(key)
            if compared:
                return VerificationEvidence(
                    verified=True,
                    method="entity_get+field_assert",
                    action=evidence.action,
                    read_action=evidence.read_action,
                    resource_id=evidence.resource_id,
                    field=",".join(sorted(compared)),
                    effect=evidence.effect,
                    detail="follow_up_fields_confirmed",
                    follow_up_attempted=True,
                    compared=tuple(trail),
                    record_updated_at=_updated_at(payload) if require_all else None,
                )
            return evidence
    except Exception as exc:  # noqa: BLE001
        if require_all:
            # Only an enumerated machine status survives; no provider response,
            # credential, record payload, or exception message escapes here.
            code = str(getattr(exc, "code", "") or "").upper()
            if code in allowed_codes:
                refused_code = code
            return replace(evidence, verified=False, detail=f"postcondition_read_refused:{refused_code}",
                           follow_up_attempted=True)
        logger.debug("field_postcondition_assert_skipped action=%s err=%s", evidence.action, exc)
    if require_all:
        return replace(evidence, verified=False, detail=f"postcondition_read_refused:{refused_code}",
                       follow_up_attempted=True)
    return evidence


def verify_sealed_write_readback(
    *,
    ctx: Any,
    invoke_action: str,
    sealed_args: dict[str, Any] | None,
    result_data: dict[str, Any] | None,
    created_not_before: Any = None,
) -> VerificationEvidence:
    """Normal-path proof of an approved (gate-sealed) write: the sealed read-back recovery settles by.

    One contract for both paths (#638 7684831261, 7684884629): the record is read back from the
    source of record through ``reconcile_uncertain_write(confirm_sealed_values=True)`` — the same
    call stale-run recovery makes — and the write is verified only when that read returns the
    approved record and every sealed changed value, equal. A provider acknowledgment or record
    existence alone never verifies. Identity: an update's record is the sealed record id, and any id
    the write response names must be that record; a create's record is the id the write response
    returned, and the read-back must find that record. Missing, different or unreadable evidence
    stays unverified. Never raises.
    """
    action = str(invoke_action or "").strip().lower()
    from app.connectors.sdk.registry import get_public_partner_action

    if get_public_partner_action(action) is not None:
        from app.connectors.sdk.verification import verify_partner_write
        return verify_partner_write(action=action, ctx=ctx, request_params=sealed_args, result_data=result_data)
    if ctx is None:
        return VerificationEvidence(False, "entity_get+field_assert", action=action, detail="no_tool_context")
    if not getattr(ctx, "connector_id", None):
        # Unbound, the read could land on another account of the same vendor (Core 7686041451).
        return VerificationEvidence(False, "entity_get+field_assert", action=action, detail="no_write_connector")
    try:
        from app.services.entity_get_verify import extract_entity_id, read_confirms_entity_id
        from app.services.outcome_reconciliation import reconcile_uncertain_write

        args = dict(sealed_args or {})
        from app.services.field_assert_verify import READ_BY_ITS_ID

        if action in READ_BY_ITS_ID:
            named, read_it, effect = READ_BY_ITS_ID[action]
            made = str((result_data or {}).get(named) or "")
            if str(args.get("connector_id") or ctx.connector_id) != str(ctx.connector_id) or not made:
                return VerificationEvidence(False, "entity_get+field_assert", action=action, detail="entity_id_absent_from_write_response" if not made else "write_connector_mismatch")
            read, each = read_it(ctx, args, made)
            done = bool(each) and all(c["match"] for c in each)
            return VerificationEvidence(done, method="entity_get+field_assert", action=action, read_action=read, resource_id=made, follow_up_attempted=True, compared=tuple(each),
                                        **({"field": ",".join(sorted(c["field"] for c in each)), "effect": effect} if done else {}),
                                        detail="follow_up_fields_confirmed" if done else "sealed_values_not_all_matched" if each else "sealed_readback_unknown:not_read")
        recon = reconcile_uncertain_write(ctx=ctx, invoke_action=action, args=args, confirm_sealed_values=True,
                                          created_not_before=created_not_before, answered=True)
        raw = dict(recon.evidence or {})
        compared = tuple(dict(c) for c in raw.get("compared") or [] if isinstance(c, dict) and c.get("field"))
        common: dict[str, Any] = {
            "method": "entity_get+field_assert",
            "action": action,
            "read_action": raw.get("read_action") or recon.lookup_action,
            "resource_id": recon.resource_id,
            "follow_up_attempted": True,
            "compared": compared,
        }
        if recon.state != "applied":
            return VerificationEvidence(False, detail=f"sealed_readback_{recon.state}:{recon.detail}", **common)
        if not recon.resource_id or not compared or not all(c.get("match") is True for c in compared):
            return VerificationEvidence(False, detail="sealed_values_not_all_matched", **common)
        data = result_data if isinstance(result_data, dict) else {}
        verb = action.rsplit(".", 1)[-1]
        is_update = any(v in verb for v in ("update", "patch", "set", "upsert"))
        returned = extract_entity_id(data)
        if is_update:
            if returned and not read_confirms_entity_id(data, recon.resource_id):
                return VerificationEvidence(False, detail="entity_id_mismatch:write_response", **common)
        elif not read_confirms_entity_id(data, recon.resource_id):
            detail = "entity_id_mismatch:write_response" if returned else "entity_id_absent_from_write_response"
            return VerificationEvidence(False, detail=detail, **common)
        return VerificationEvidence(
            True,
            field=",".join(sorted(str(c["field"]) for c in compared)),
            effect="updated" if is_update else "created",
            detail="follow_up_fields_confirmed",
            **common,
        )
    except Exception as exc:  # noqa: BLE001
        logger.info("verify_sealed_write_readback_failed action=%s err=%s", action, exc)
        return VerificationEvidence(False, "error", action=action, detail=f"verifier_error:{type(exc).__name__}")


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class OutcomeRollup:
    """Truthful aggregate over the consequential children of one objective."""

    consequential: int
    verified: int
    unverified: int
    failed: int
    mismatched: int
    succeeded: int

    @property
    def status(self) -> str:
        """completed | partial_success | verification_inconclusive | failed."""
        if self.failed and not self.succeeded:
            return "failed"
        if self.failed or self.mismatched:
            return "partial_success" if (self.verified or self.succeeded) else "failed"
        if self.unverified:
            return "verification_inconclusive"
        return "completed"

    def as_dict(self) -> dict[str, Any]:
        return {
            "consequential": self.consequential,
            "verified": self.verified,
            "unverified": self.unverified,
            "failed": self.failed,
            "mismatched": self.mismatched,
            "succeeded": self.succeeded,
            "status": self.status,
        }


def rollup(children: Iterable[dict[str, Any]]) -> OutcomeRollup:
    """Each child: {"consequential": bool, "success": bool, "skipped": bool, evidence…}."""
    consequential = verified = unverified = failed = mismatched = succeeded = 0
    for child in children:
        if not isinstance(child, dict) or child.get("skipped"):
            continue
        if child.get("consequential") and is_uncertain(child):
            # The effect may exist: neither a failure nor a proven success.
            consequential += 1
            unverified += 1
            continue
        ok = bool(child.get("success"))
        if ok:
            succeeded += 1
        else:
            failed += 1
        if not child.get("consequential"):
            continue
        consequential += 1
        if not ok:
            continue
        if evidence_is_mismatch(child):
            mismatched += 1
        elif evidence_is_verified(child):
            verified += 1
        else:
            unverified += 1
    return OutcomeRollup(consequential, verified, unverified, failed, mismatched, succeeded)


def is_uncertain(obj: Any) -> bool:
    """True when a write's provider-side effect is unknown (ambiguous delivery)."""
    if not isinstance(obj, dict):
        return False
    if obj.get("outcome_uncertain") is True:
        return True
    return str(obj.get("error_code") or "").strip().lower() == "outcome_uncertain"


def child_from_tool_call(call: dict[str, Any] | None) -> dict[str, Any]:
    """Rollup child for one registry tool call recorded by ReAct / agents."""
    row = call if isinstance(call, dict) else {}
    result = row.get("result") if isinstance(row.get("result"), dict) else {}
    action = str(result.get("action") or row.get("action") or row.get("invoke_action") or "")
    child: dict[str, Any] = {
        "action": action,
        "consequential": is_write_action(action) if action else False,
        "success": result.get("success") is True,
    }
    if isinstance(result.get("verification"), dict):
        child["verification"] = result["verification"]
    if is_uncertain(result):
        child["outcome_uncertain"] = True
    return child


def outcome_from_tool_calls(tool_calls: Iterable[dict[str, Any]] | None) -> OutcomeRollup:
    """Truthful outcome of an agent / ReAct run from its recorded tool calls.

    Only writes count: a failed exploratory read that the agent recovered from is
    not a partial outcome. With no writes the rollup is ``completed`` and the
    agent's answer is the deliverable.
    """
    children = (child_from_tool_call(call) for call in (tool_calls or []))
    return rollup(child for child in children if child["consequential"])

