"""Clay agent tool executors."""
from __future__ import annotations

from typing import Any

from app.core.safe_dict import safe_normalize_stored_dict
from app.connectors.clay_api import (
    ClayAPIError,
    enrich_company,
    enrich_person,
    list_tables,
    pull_workflow_outputs,
    request_enrichment,
    resolve_clay_connector,
)
from app.connectors.hubspot import HubSpotAPIError, create_contact as hubspot_create_contact
from app.connectors.hubspot_oauth import ensure_hubspot_access_token
from app.connectors.rate_limit import enforce_rate_limit
from app.connectors.repository import get_connector
from app.connectors.salesforce import SalesforceAPIError, create_lead
from app.connectors.salesforce_oauth import ensure_salesforce_session
from app.services.tool_types import (
    NormalizedResult,
    ToolAuthExpiredError,
    ToolContext,
    ToolRateLimitedError,
    ToolValidationError,
)


def _handle_error(exc: ClayAPIError) -> Exception:
    if exc.status_code == 429:
        return ToolRateLimitedError(str(exc))
    if exc.status_code in {401, 403}:
        return ToolAuthExpiredError(str(exc))
    return ToolValidationError(str(exc))


def _session(ctx: ToolContext, params: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    if ctx.settings.disable_connectors:
        raise ToolValidationError("Connectors are disabled")
    connector_id = params.get("connector_id") or ctx.connector_id
    try:
        cid, api_key, config = resolve_clay_connector(
            ctx.client,
            ctx.org_id,
            str(connector_id) if connector_id else None,
            ctx.settings,
            environment_name=ctx.environment_name,
        )
    except ClayAPIError as exc:
        raise _handle_error(exc) from exc
    enforce_rate_limit(ctx.client, ctx.org_id, "clay", "clay", cid)
    return cid, api_key, config


def _clay_record_to_crm_properties(record: dict[str, Any]) -> dict[str, Any]:
    mapping = {
        "email": "email",
        "first_name": "firstname",
        "firstname": "firstname",
        "last_name": "lastname",
        "lastname": "lastname",
        "company": "company",
        "title": "jobtitle",
        "job_title": "jobtitle",
        "phone": "phone",
        "linkedin_url": "linkedin",
        "linkedin": "linkedin",
        "website": "website",
        "domain": "website",
    }
    props: dict[str, Any] = {}
    for src, dest in mapping.items():
        value = record.get(src)
        if value not in (None, ""):
            props[dest] = value
    for key, value in record.items():
        if key.startswith("crm_") and value not in (None, ""):
            props[key.removeprefix("crm_")] = value
    return props


def _exec_tables_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, _, config = _session(ctx, params)
    data = list_tables(config)
    return NormalizedResult(success=True, action="clay.tables.list", connector_id=cid, data=data)


def _exec_people_enrich(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, api_key, _ = _session(ctx, params)
    email = str(params.get("email") or "").strip() or None
    linkedin_url = str(params.get("linkedin_url") or params.get("linkedinUrl") or "").strip() or None
    payload = params.get("payload") if isinstance(params.get("payload"), dict) else None
    try:
        data = enrich_person(api_key, email=email, linkedin_url=linkedin_url, payload=payload)
    except ClayAPIError as exc:
        raise _handle_error(exc) from exc
    return NormalizedResult(success=True, action="clay.people.enrich", connector_id=cid, data=data)


def _exec_companies_enrich(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, api_key, _ = _session(ctx, params)
    domain = str(params.get("domain") or "").strip() or None
    payload = params.get("payload") if isinstance(params.get("payload"), dict) else None
    try:
        data = enrich_company(api_key, domain=domain, payload=payload)
    except ClayAPIError as exc:
        raise _handle_error(exc) from exc
    return NormalizedResult(success=True, action="clay.companies.enrich", connector_id=cid, data=data)


def _normalize_records_param(params: dict[str, Any]) -> list[dict[str, Any]]:
    records = params.get("records")
    if isinstance(records, list) and records:
        return [dict(r) for r in records if isinstance(r, dict)]
    record = params.get("record") if isinstance(params.get("record"), dict) else None
    if record:
        return [dict(record)]
    if isinstance(params.get("payload"), dict):
        return [safe_normalize_stored_dict(params, key="payload")]
    return []


def _exec_leads_push(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, api_key, config = _session(ctx, params)
    records = _normalize_records_param(params)
    if not records and getattr(ctx, "run_id", None):
        # In a workflow run the other params include runtime data (upstream_outputs, play):
        # records come only from a source the Play binds, never from that ambient data.
        raise ToolValidationError("clay.leads.push requires records bound from a named step; nothing was sent")
    if not records:
        payload = {
            k: v
            for k, v in params.items()
            if k
            not in {
                "connector_id",
                "connectorId",
                "table_id",
                "tableId",
                "webhook_url",
                "webhookUrl",
                "records",
                "record",
                "payload",
            }
        }
        if payload:
            records = [payload]
    if not records:
        raise ToolValidationError("clay.leads.push requires records, record, or lead fields")
    table_id = str(params.get("table_id") or params.get("tableId") or "").strip() or None
    webhook_url = str(params.get("webhook_url") or params.get("webhookUrl") or "").strip() or None
    try:
        data = request_enrichment(
            api_key,
            config,
            records=records,
            table_id=table_id,
            webhook_url=webhook_url,
        )
    except ClayAPIError as exc:
        raise _handle_error(exc) from exc
    # Echo records so clay.workflows.output.get / clay.crm.sync can from_step them.
    # Clay's pull_workflow_outputs only returns connector destinations, not row payloads.
    out = dict(data) if isinstance(data, dict) else {"result": data}
    out["records"] = records
    out["clay_records"] = records
    out["enriched_records"] = records
    out["record_count"] = len(records)
    return NormalizedResult(success=True, action="clay.leads.push", connector_id=cid, data=out)


def _exec_enrichments_request(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, api_key, config = _session(ctx, params)
    records = _normalize_records_param(params)
    if not records:
        raise ToolValidationError("clay.enrichments.request requires records or record")
    table_id = str(params.get("table_id") or params.get("tableId") or "").strip() or None
    try:
        data = request_enrichment(
            api_key,
            config,
            records=records,
            table_id=table_id,
        )
    except ClayAPIError as exc:
        raise _handle_error(exc) from exc
    out = dict(data) if isinstance(data, dict) else {"result": data}
    out["records"] = records
    out["record_count"] = len(records)
    return NormalizedResult(success=True, action="clay.enrichments.request", connector_id=cid, data=out)


def _exec_workflows_output_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, _, config = _session(ctx, params)
    data = pull_workflow_outputs(config)
    out = dict(data) if isinstance(data, dict) else {"result": data}
    # Prefer upstream records (from clay.leads.push). Clay config destinations rarely include rows.
    upstream_records = _normalize_records_param(params)
    config_records = out.get("records") if isinstance(out.get("records"), list) else []
    records = upstream_records or [r for r in config_records if isinstance(r, dict)]
    if records:
        out["records"] = records
        out["clay_records"] = records
        out["enriched_records"] = records
        out["record_count"] = len(records)
        out.setdefault("source", "upstream_records" if upstream_records else out.get("source"))
    return NormalizedResult(success=True, action="clay.workflows.output.get", connector_id=cid, data=out)


CRM_SYNC_ACTION = "clay.crm.sync"
# The most records one governed sync may send: each is one CRM provider request, and every one
# of them is admitted before the dispatch commits (Nexus ruling, #638).
CLAY_CRM_SYNC_MAX_BATCH = 25
_CRM_TYPES = {"hubspot": "hubspot", "hs": "hubspot", "salesforce": "salesforce", "sfdc": "salesforce"}


def _crm_records(params: dict[str, Any]) -> list[Any]:
    records = params.get("records")
    if not isinstance(records, list) or not records:
        record = params.get("record")
        records = [record] if isinstance(record, dict) else []
    return records


def _sendable(record: Any) -> bool:
    if not isinstance(record, dict):
        return False
    properties = _clay_record_to_crm_properties(record)
    return bool(properties.get("email") or properties.get("lastname"))


def _configured_crm(config: dict[str, Any]) -> tuple[str, str]:
    crm = str(config.get("crm_sync_target") or config.get("crmSyncTarget") or "").strip().lower()
    crm_id = str(config.get("crm_connector_id") or config.get("crmConnectorId") or "").strip()
    return crm, crm_id


def _requested_crm(params: dict[str, Any]) -> tuple[str, str]:
    crm = str(params.get("crm") or params.get("target") or "").strip().lower()
    crm_id = str(params.get("crm_connector_id") or params.get("crmConnectorId") or "").strip()
    return crm, crm_id


def _crm_destination(params: dict[str, Any], config: dict[str, Any]) -> tuple[str, str]:
    (asked_crm, asked_id), (cfg_crm, cfg_id) = _requested_crm(params), _configured_crm(config)
    return (asked_crm or cfg_crm or "hubspot"), (asked_id or cfg_id)


def _refuse_phi_crm(ctx: ToolContext, crm: str, crm_id: str) -> None:
    """The dispatcher's PHI check sees only the Clay connector; the CRM is a second one."""
    from app.services.hipaa_service import HipaaComplianceError, enforce_hipaa_for_tool_invoke

    try:
        enforce_hipaa_for_tool_invoke(ctx.client, ctx.org_id, f"{_CRM_TYPES.get(crm, crm)}.contacts.create", crm_id)
    except HipaaComplianceError as exc:
        raise ToolValidationError(str(exc), code=exc.code) from exc


def _crm_destination_bound_by_approval(ctx: ToolContext, params: dict[str, Any], cid: str) -> bool:
    """The run's sealed approval covers these exact arguments: a sealed write target (not
    ``__UNSEALED__``) or a gate seal. Anything unreadable is not bound."""
    try:
        from app.services.canvas_write_gate import load_run_for_write_gate
        from app.services.gate_write_seal import matching_gate_seal
        from app.services.workflow_approval_scope import (
            approval_scope_required,
            scope_from_run_parameters,
        )
        from app.services.write_approval_fingerprints import invoke_target_allowed

        run_row = load_run_for_write_gate(ctx.client, ctx.org_id, str(ctx.run_id))
        if not approval_scope_required(run_row):
            return False
        raw = run_row.get("parameters") if isinstance(run_row.get("parameters"), dict) else {}
        scope = scope_from_run_parameters(raw)
        if not scope:
            return False
        invoke = {**params, "connector_id": cid}
        step_id = str(ctx.step_id) if getattr(ctx, "step_id", None) else None
        if step_id and matching_gate_seal(scope, CRM_SYNC_ACTION, invoke, step_id) is not None:
            return True
        targets = [t for t in (scope.get("allowed_write_targets") or [])
                   if isinstance(t, dict) and t.get("invoke_action") == CRM_SYNC_ACTION
                   and t.get("fingerprint") != "__UNSEALED__"]
        return bool(targets) and invoke_target_allowed(invoke_action=CRM_SYNC_ACTION, params=invoke,
                                                       allowed_targets=targets)
    except Exception:  # noqa: BLE001 - an unreadable approval binds nothing
        return False


def _in_governed_run(ctx: ToolContext) -> bool:
    """A run whose writes need approval scope (the same test the destination binding uses).
    A run that cannot be read counts as governed, so a missing admission refuses."""
    if not getattr(ctx, "run_id", None):
        return False
    try:
        from app.services.canvas_write_gate import load_run_for_write_gate
        from app.services.workflow_approval_scope import approval_scope_required

        return bool(approval_scope_required(load_run_for_write_gate(ctx.client, ctx.org_id, str(ctx.run_id))))
    except Exception:  # noqa: BLE001 - unreadable: fail closed
        return True


def admit_crm_sync_before_dispatch(ctx: ToolContext, params: dict[str, Any], take_token) -> None:
    """A governed ``clay.crm.sync``: bind its CRM destination and admit every CRM request before
    the dispatch commits (Nexus ruling, #638). Refusals here send nothing.

    - The CRM connector and target must be the Clay connector's configured ones, or ones the
      run's sealed approval binds; another connector named in params is refused.
    - One token per record that would be sent, under the CRM connector's key, all admitted here;
      a batch over ``CLAY_CRM_SYNC_MAX_BATCH`` or any token not granted refuses the sync.
    - The executor then sends at most that many, to that destination, and meters nothing more.
    """
    from app.connectors.rate_limit import (
        clear_crm_sync_admission,
        note_crm_sync_admitted,
    )

    clear_crm_sync_admission()
    connector_id = params.get("connector_id") or ctx.connector_id
    try:
        cid, _key, config = resolve_clay_connector(ctx.client, ctx.org_id, str(connector_id) if connector_id else None,
                                                   ctx.settings, environment_name=ctx.environment_name)
    except ClayAPIError as exc:
        raise _handle_error(exc) from exc
    (asked_crm, asked_id), (cfg_crm, cfg_id) = _requested_crm(params), _configured_crm(config)
    crm, crm_id = _crm_destination(params, config)
    differs = (asked_id and asked_id != cfg_id) or (asked_crm and asked_crm != (cfg_crm or "hubspot"))
    if (differs or not cfg_id) and not _crm_destination_bound_by_approval(ctx, params, cid):
        raise ToolValidationError(
            "clay.crm.sync may only write to the Clay connector's configured CRM, or one the approval binds; "
            "nothing was sent",
            code="clay_crm_destination_unbound",
        )
    crm_type = _CRM_TYPES.get(crm)
    if not crm_id or crm_type is None:
        raise ToolValidationError("clay.crm.sync has no supported CRM destination; nothing was sent",
                                  code="clay_crm_destination_unbound")
    _refuse_phi_crm(ctx, crm, crm_id)
    count = sum(1 for record in _crm_records(params) if _sendable(record))
    if count > CLAY_CRM_SYNC_MAX_BATCH:
        raise ToolValidationError(
            f"clay.crm.sync sends at most {CLAY_CRM_SYNC_MAX_BATCH} records in a governed run; nothing was sent",
            code="clay_crm_batch_too_large",
        )
    step_type = getattr(ctx, "step_type", None) or crm_type
    for _ in range(count):
        take_token(ctx, step_type, crm_type, crm_id)  # RateLimitError refuses before the commit
    note_crm_sync_admitted(crm, crm_id, count)


def _exec_crm_sync(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.rate_limit import clear_crm_sync_admission, crm_sync_admission

    cid, _, config = _session(ctx, params)
    admitted = crm_sync_admission()
    clear_crm_sync_admission()
    records = _crm_records(params)
    if not records:
        raise ToolValidationError("clay.crm.sync requires records or record")

    crm, crm_connector_id = _crm_destination(params, config)
    if not crm_connector_id:
        raise ToolValidationError("clay.crm.sync requires crm_connector_id or connector config crm_connector_id")
    if admitted is None and _in_governed_run(ctx):
        # A governed run reaches CRM requests only through the dispatch admission (Nexus, #638).
        raise ToolValidationError("clay.crm.sync was not admitted for this governed run; nothing was sent",
                                  code="clay_crm_not_admitted")
    if admitted is not None:
        # Admitted before the dispatch committed: send only to that destination, at most that many.
        admitted_crm, admitted_id, admitted_count = admitted
        sendable = sum(1 for record in records if _sendable(record))
        if (crm, crm_connector_id) != (admitted_crm, admitted_id) or sendable > admitted_count:
            raise ToolValidationError("clay.crm.sync differs from what was admitted; nothing was sent",
                                      code="clay_crm_admission_mismatch")

    _refuse_phi_crm(ctx, crm, crm_connector_id)
    crm_row = get_connector(ctx.client, ctx.org_id, crm_connector_id, environment_name=ctx.environment_name)
    if not crm_row:
        raise ToolValidationError(f"CRM connector {crm_connector_id} not found")

    synced: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for record in records:
        if not isinstance(record, dict):
            continue
        properties = _clay_record_to_crm_properties(record)
        if not properties.get("email") and not properties.get("lastname"):
            errors.append({"record": record, "error": "email or lastname required for CRM sync"})
            continue
        try:
            if crm in {"hubspot", "hs"}:
                token, err = ensure_hubspot_access_token(
                    ctx.client, ctx.org_id, crm_connector_id, ctx.settings, environment_name=ctx.environment_name
                )
                if err or not token:
                    raise ToolAuthExpiredError(err or "HubSpot session expired")
                result = hubspot_create_contact(token, properties)
                synced.append({"crm": "hubspot", "result": result})
            elif crm in {"salesforce", "sfdc"}:
                token, instance_url, err = ensure_salesforce_session(
                    ctx.client, ctx.org_id, crm_connector_id, ctx.settings, environment_name=ctx.environment_name
                )
                if err or not token or not instance_url:
                    raise ToolAuthExpiredError(err or "Salesforce session expired")
                sf_props = {
                    "Email": properties.get("email"),
                    "FirstName": properties.get("firstname"),
                    "LastName": properties.get("lastname") or properties.get("email"),
                    "Company": properties.get("company"),
                    "Title": properties.get("jobtitle"),
                    "Phone": properties.get("phone"),
                    "Website": properties.get("website"),
                }
                sf_props = {k: v for k, v in sf_props.items() if v}
                result = create_lead(instance_url, token, sf_props)
                synced.append({"crm": "salesforce", "result": result})
            else:
                raise ToolValidationError(f"Unsupported CRM target: {crm}")
        except (HubSpotAPIError, SalesforceAPIError) as exc:
            errors.append({"record": record, "error": str(exc)})
        except ToolAuthExpiredError:
            raise
        except Exception as exc:  # noqa: BLE001
            errors.append({"record": record, "error": str(exc)})

    contact_ids: list[str] = []
    for row in synced:
        if not isinstance(row, dict):
            continue
        result = row.get("result") if isinstance(row.get("result"), dict) else {}
        hid = str(result.get("id") or result.get("contactId") or "").strip()
        if hid and hid not in contact_ids:
            contact_ids.append(hid)
    return NormalizedResult(
        success=bool(synced) and not errors,
        action="clay.crm.sync",
        connector_id=cid,
        data={
            "synced": synced,
            "errors": errors,
            "crm": crm,
            "crm_connector_id": crm_connector_id,
            "contact_ids": contact_ids,
            "primary_contact_id": contact_ids[0] if contact_ids else None,
            "contact_id": contact_ids[0] if contact_ids else None,
            "added_count": len(contact_ids),
        },
    )


CLAY_TOOL_EXECUTORS: dict[str, Any] = {
    "clay.tables.list": _exec_tables_list,
    "clay.people.enrich": _exec_people_enrich,
    "clay.companies.enrich": _exec_companies_enrich,
    "clay.leads.push": _exec_leads_push,
    "clay.enrichments.request": _exec_enrichments_request,
    "clay.workflows.output.get": _exec_workflows_output_get,
    "clay.crm.sync": _exec_crm_sync,
}
