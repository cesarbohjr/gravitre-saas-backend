"""Exact SDK read-back under the existing Core outcome/receipt path.

A provider acknowledgment is not verification and verified postconditions are
not evidence of a business KPI. Only the approved request and independent,
same-account read are used to compare state.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Any

from app.connectors.sdk.registry import (
    get_public_partner_action, get_public_partner_verification,
    partner_registry_revision,
)

_MISSING = object()
# Only server/runtime routing fields are excluded from the closed effect schema.
_METADATA = frozenset({
    "connector_id", "_gravitre_idempotency_key", "_capability_resolved_from",
    "_capability_resolved_vendor", "_approved_measurement_source",
})


def _at(data: Any, path: str) -> Any:
    for part in path.split("."):
        if not isinstance(data, dict) or part not in data:
            return _MISSING
        data = data[part]
    return data


def _id(value: Any) -> str | None:
    if type(value) not in (str, int) or not str(value) or str(value) != str(value).strip():
        return None
    return str(value)


def _scalar(value: Any) -> bool:
    return value is None or type(value) in (str, int, float, bool)


def bind_partner_verification_context(ctx: Any, action: str, result_connector_id: Any) -> Any:
    """Use the actual successful invoke's account, not an inferred entity id."""
    if get_public_partner_action(action) is None:
        return ctx
    if ctx is None or not result_connector_id:
        return None
    cid = str(result_connector_id)
    if getattr(ctx, "connector_id", None) and str(ctx.connector_id) != cid:
        return None
    return replace(ctx, connector_id=cid)


def verify_partner_write(
    *, action: str, ctx: Any, request_params: dict[str, Any] | None,
    result_data: dict[str, Any] | None = None,
):
    """Check the exact record; failures in registry/readback handling stay unverified."""
    from app.services.outcome_verification import VerificationEvidence

    try:
        return _verify_partner_fields(action=action, ctx=ctx, request_params=request_params, result_data=result_data)
    except Exception:
        # SDK-specific evidence must never escape into the generic verification
        # path, or make an uncertain committed write eligible for a retry.
        return VerificationEvidence(False, "sdk_field_assert", action=action,
                                    detail="sdk_verification_unavailable", effect="accepted_async")


def _verify_partner_fields(
    *, action: str, ctx: Any, request_params: dict[str, Any] | None,
    result_data: dict[str, Any] | None = None,
):
    from app.services.outcome_verification import VerificationEvidence

    common = {"action": action, "method": "sdk_field_assert"}
    def closed(detail: str, **kw: Any) -> VerificationEvidence:
        return VerificationEvidence(False, detail=detail, effect="accepted_async", **common, **kw)

    revision = partner_registry_revision()
    proof = get_public_partner_verification(action)
    if proof is None:
        return closed("sdk_source_check_not_declared")
    read_action = f"{action.split('.', 1)[0]}.{proof.read_action}"
    common["read_action"] = read_action
    read_spec = get_public_partner_action(read_action)
    if read_spec is None or read_spec.kind != "read":
        return closed("sdk_read_action_unavailable")
    if ctx is None or not getattr(ctx, "connector_id", None):
        return closed("no_write_connector")
    if not getattr(ctx, "client", None) or not getattr(ctx, "org_id", None):
        return closed("no_tool_context")
    if not isinstance(request_params, dict):
        return closed("sdk_request_unavailable")
    if request_params.get("connector_id") and str(request_params["connector_id"]) != str(ctx.connector_id):
        return closed("connector_disagrees_with_approved_source")
    args = {k: v for k, v in request_params.items() if k not in _METADATA}
    record = _id(args.get(proof.record_id_param))
    if record is None or set(args) - {proof.record_id_param, *proof.fields}:
        return closed("sdk_request_not_covered")
    common["resource_id"] = record
    assertions = {key: args[key] for key in proof.fields if key in args}
    write_spec = get_public_partner_action(action)
    if (write_spec is None or not (set(write_spec.input_schema.get("required", [])) - {"connector_id"}).issubset(args)
            or not assertions or any(not _scalar(value) for value in assertions.values())):
        return closed("sdk_request_not_covered")
    # A returned record, when present, must not contradict the approved record.
    returned = _at(result_data, proof.record_path)
    if isinstance(returned, dict) and proof.record_id_field in returned:
        if _id(returned[proof.record_id_field]) != record:
            return closed("entity_id_mismatch:write_response")
    try:
        from app.services.sealed_read_execution import invoke_compiled_read
        out = invoke_compiled_read(ctx, read_action, {
            proof.read_id_param: args[proof.record_id_param], "connector_id": str(ctx.connector_id),
        })
    except Exception:
        return closed("sdk_read_failed", follow_up_attempted=True)
    common["follow_up_attempted"] = True
    if (partner_registry_revision() != revision or not getattr(out, "success", False)
            or getattr(out, "action", None) != read_action
            or getattr(out, "connector_id", None) != str(ctx.connector_id)):
        return closed("sdk_read_source_unconfirmed")
    observed_record = _at(getattr(out, "data", None), proof.record_path)
    if not isinstance(observed_record, dict) or _id(observed_record.get(proof.record_id_field)) != record:
        return closed("entity_id_mismatch:readback")
    compared = []
    for key, expected in assertions.items():
        observed = _at(observed_record, proof.fields[key])
        match = observed is not _MISSING and type(observed) is type(expected) and observed == expected
        # Avoid copying arbitrary provider bodies or mutation values to outcome metadata.
        compared.append({"field": key, "match": match,
                         "observed_present": observed is not _MISSING})
    if not all(item["match"] for item in compared):
        detail = ("requested_field_unobserved" if any(not item["observed_present"] for item in compared)
                  else "field_value_mismatch")
        return closed(detail, compared=tuple(compared))
    return VerificationEvidence(True, detail="follow_up_fields_confirmed", effect="updated",
                                field=",".join(sorted(assertions)), compared=tuple(compared), **common)
