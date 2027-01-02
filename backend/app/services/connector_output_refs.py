"""Collect vendor/deep-link refs from workflow step output snapshots.

Used so Runs + BusinessOutcome can surface “open completed work in Apollo/HubSpot”
instead of only a generic /runs/{id} link.
"""
from __future__ import annotations

from typing import Any

from app.core.safe_dict import safe_normalize_stored_dict

_URL_KEYS = (
    "external_url",
    "result_url",
    "url",
    "html_url",
    "permalink",
    "web_url",
    "link",
)


def _first_http_url(*candidates: Any) -> str | None:
    for value in candidates:
        text = str(value or "").strip()
        if text.startswith("http://") or text.startswith("https://"):
            return text
    return None


def _snapshot_of(step: dict[str, Any]) -> dict[str, Any]:
    raw = step.get("output_snapshot")
    if isinstance(raw, dict):
        return raw
    # Some callers flatten the snapshot onto the step row.
    return step if isinstance(step, dict) else {}


def extract_step_output_ref(step: dict[str, Any]) -> dict[str, Any] | None:
    """Normalize one step into a compact output ref for UI/evidence."""
    if not isinstance(step, dict):
        return None
    snap = _snapshot_of(step)
    nested = snap.get("data") if isinstance(snap.get("data"), dict) else {}
    structured = snap.get("structured") if isinstance(snap.get("structured"), dict) else {}

    external = _first_http_url(
        snap.get("external_url"),
        *(snap.get(k) for k in _URL_KEYS),
        *(nested.get(k) for k in _URL_KEYS),
        *(structured.get(k) for k in _URL_KEYS),
        step.get("external_url"),
        step.get("result_url"),
    )
    gravitre_url = None
    for key in ("result_url", "url"):
        candidate = str(snap.get(key) or step.get(key) or "").strip()
        if candidate.startswith("/") and not candidate.startswith("//"):
            gravitre_url = candidate
            break

    invoke_action = str(
        snap.get("invoke_action")
        or snap.get("action")
        or step.get("invoke_action")
        or ""
    ).strip() or None
    integration = str(
        snap.get("integration")
        or (invoke_action.split(".", 1)[0] if invoke_action and "." in invoke_action else "")
        or step.get("integration")
        or ""
    ).strip() or None
    summary = str(
        snap.get("summary")
        or step.get("summary")
        or snap.get("message")
        or ""
    ).strip()[:500] or None
    entity_id = str(
        snap.get("entity_id")
        or snap.get("list_id")
        or snap.get("contact_id")
        or snap.get("id")
        or nested.get("list_id")
        or nested.get("contact_id")
        or nested.get("id")
        or ""
    ).strip() or None
    outcome_effect = str(snap.get("outcome_effect") or "").strip() or None
    already_existed = bool(snap.get("already_existed") is True)
    added_count = snap.get("added_count")
    if added_count is None:
        added_count = nested.get("added_count")
    contact_count = snap.get("contact_count")
    if contact_count is None:
        contact_count = nested.get("contact_count")
    entity_ids = snap.get("entity_ids") or nested.get("entity_ids") or snap.get("contact_ids")
    contact_id = str(snap.get("contact_id") or nested.get("contact_id") or "").strip() or None

    if not any((external, gravitre_url, entity_id, summary, invoke_action)):
        return None

    ref: dict[str, Any] = {
        "label": str(step.get("step_name") or step.get("name") or step.get("label") or invoke_action or "Step"),
        "status": str(step.get("status") or ("completed" if snap.get("success") else "unknown")),
        "summary": summary,
        "invoke_action": invoke_action,
        "integration": integration,
        "external_url": external,
        "result_url": gravitre_url,
        "entity_id": entity_id,
        "outcome_effect": outcome_effect,
        "already_existed": already_existed,
        "success": bool(snap.get("success", str(step.get("status") or "").lower() in {"completed", "success"})),
    }
    if added_count is not None:
        ref["added_count"] = added_count
    if contact_count is not None:
        ref["contact_count"] = contact_count
    if isinstance(entity_ids, list):
        ref["entity_ids"] = entity_ids
    if contact_id:
        ref["contact_id"] = contact_id
    record_ids = _record_ids(snap, nested)
    if record_ids:
        ref["record_ids"] = record_ids
    measured_by = safe_normalize_stored_dict(snap, key="measured_by")
    if measured_by:
        ref["measured_by"] = {str(k): str(v)[:500] for k, v in measured_by.items() if isinstance(v, (str, int))}
    if snap.get("connector_used"):
        ref["connector_used"] = str(snap["connector_used"])
    evidence = safe_normalize_stored_dict(snap, key="record_read_source").get("connector_id")
    if evidence:
        ref["evidence_connector_id"] = str(evidence)
    params_ids = safe_normalize_stored_dict(snap, key="params_ids")
    if params_ids:
        ref["params_ids"] = params_ids
    return ref


def _param_record_ids(params: dict[str, Any] | None, *, action: str = "") -> dict[str, str]:
    """Record identifiers a step was invoked with, including declared SDK record parameters."""
    # The public SDK declaration is validated at registration (a closed write
    # schema and exact record ID). Only that identifier is added; arbitrary
    # payload fields, status values, and unregistered action hints stay out.
    declared_id = None
    if action:
        from app.connectors.sdk.registry import get_public_partner_verification
        proof = get_public_partner_verification(action)
        declared_id = proof.record_id_param if proof is not None else None
    out: dict[str, str] = {}
    for key, value in (params or {}).items():
        name = str(key)
        if not (name.endswith("_id") or name in {"id", "page_url", "url"} or name == declared_id):
            continue
        if isinstance(value, (str, int)) and not isinstance(value, bool) and str(value).strip():
            out[name] = str(value).strip()[:500]
    return out


# Record kinds whose ids let Outcome Pack recipes re-read what a step wrote.
_RECORD_KINDS = (
    "contact", "company", "deal", "opportunity", "lead", "ticket", "subscription",
    "meeting", "page", "person", "account", "invoice",
)


def _record_ids(snap: dict[str, Any], nested: dict[str, Any]) -> dict[str, str]:
    """``{kind: id}`` for records a step returned (``{"deal": {"id": ...}}`` or ``deal_id``)."""
    out: dict[str, str] = {}
    for kind in _RECORD_KINDS:
        for source in (snap, nested):
            obj = source.get(kind)
            value = obj.get("id") if isinstance(obj, dict) else None
            value = value or source.get(f"{kind}_id")
            if kind == "page":
                value = value or source.get("page_url")
            text = str(value).strip() if value not in (None, "") else ""
            if text:
                out[kind] = text
                break
    return out


def collect_connector_output_refs(steps: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    refs: list[dict[str, Any]] = []
    for step in steps or []:
        if not isinstance(step, dict):
            continue
        ref = extract_step_output_ref(step)
        if ref:
            refs.append(ref)
    return refs


def primary_vendor_url(refs: list[dict[str, Any]]) -> str | None:
    for ref in refs:
        url = _first_http_url(ref.get("external_url"), ref.get("result_url"))
        if url:
            return url
    return None


def enrich_invoke_tool_snapshot(
    *,
    action: str,
    data: dict[str, Any],
    success: bool = True,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Stamp outcome_effect + deep links onto invoke_tool step snapshots."""
    from app.services.connector_outcome_effects import classify_write_effect

    payload = dict(data or {})
    ids = _param_record_ids(params, action=action)
    if ids:
        payload["params_ids"] = ids
    nested = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    external = _first_http_url(
        payload.get("external_url"),
        *(payload.get(k) for k in _URL_KEYS),
        *(nested.get(k) for k in _URL_KEYS),
    )
    if external and not payload.get("external_url"):
        payload["external_url"] = external
    payload["invoke_action"] = action
    if "." in action:
        payload.setdefault("integration", action.split(".", 1)[0])
    if not payload.get("summary"):
        for key in ("message", "body", "detail"):
            text = str(payload.get(key) or "").strip()
            if text:
                payload["summary"] = text[:2000]
                break
    effect = classify_write_effect(
        invoke_action=action,
        result_data=payload,
        success=success,
        metadata={"already_existed": bool(payload.get("already_existed"))},
    )
    payload["outcome_effect"] = effect
    if payload.get("already_existed") is True or effect == "already_existed":
        payload["already_existed"] = True
    payload["success"] = success
    return payload
