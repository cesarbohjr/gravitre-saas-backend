"""HubSpot CRM API client.

v1 (STA-15): contacts.get/update, notes.create, deals.update_stage, sequences.enroll
v2: contacts.create/search, deals.get/create/update, lists.add_contact
"""
from __future__ import annotations

import time
from typing import Any

import httpx

from app.connectors.resend import may_send_again, spread

HUBSPOT_API_BASE = "https://api.hubapi.com"
TIMEOUT_SEC = 30.0
MAX_RETRIES = 2
RETRY_BACKOFF_SEC = 1.0


class HubSpotAPIError(Exception):
    def __init__(self, message: str, *, status_code: int | None = None, details: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.details = details


def _request(
    method: str,
    path: str,
    access_token: str,
    *,
    json_body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    retries: int = MAX_RETRIES,
    request_timeout: float = TIMEOUT_SEC,
) -> dict[str, Any]:
    url = f"{HUBSPOT_API_BASE}{path}"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            with httpx.Client(timeout=request_timeout) as client:
                response = client.request(method, url, headers=headers, json=json_body, params=params)
            if attempt < retries and may_send_again(method, path, status=response.status_code):
                time.sleep(spread(RETRY_BACKOFF_SEC * (attempt + 1)))
                continue
            if response.status_code >= 400:
                detail: Any = None
                try:
                    detail = response.json()
                except Exception:
                    detail = response.text[:500]
                raise HubSpotAPIError(
                    f"HubSpot API {response.status_code}: {path}",
                    status_code=response.status_code,
                    details=detail,
                )
            if not response.text:
                return {}
            return response.json()
        except HubSpotAPIError:
            raise
        except httpx.TimeoutException as exc:
            last_error = exc
            if attempt < retries and may_send_again(method, path, error=exc):
                time.sleep(spread(RETRY_BACKOFF_SEC * (attempt + 1)))
                continue
            raise HubSpotAPIError("HubSpot API timeout") from exc
        except httpx.HTTPError as exc:
            last_error = exc
            if attempt < retries and may_send_again(method, path, error=exc):
                time.sleep(spread(RETRY_BACKOFF_SEC * (attempt + 1)))
                continue
            raise HubSpotAPIError(str(exc)) from exc
    raise HubSpotAPIError(str(last_error or "HubSpot request failed"))


def _as_text(value: Any) -> str:
    """HubSpot takes every value as text, and no value as empty text. Its yes/no fields only take lower case."""
    if value is None:
        return ""
    return ("true" if value else "false") if isinstance(value, bool) else str(value)


def list_properties(access_token: str, object_type: str) -> list[dict[str, Any]]:
    """Every field this account has on a record type, its own fields included."""
    data = _request("GET", f"/crm/v3/properties/{object_type}", access_token, params={"archived": "false"})
    return [row for row in data.get("results") or [] if isinstance(row, dict)]


def get_contact(
    access_token: str,
    *,
    contact_id: str | None = None,
    email: str | None = None,
    properties: list[str] | None = None,
) -> dict[str, Any]:
    props = properties or ["email", "firstname", "lastname", "company", "lifecyclestage"]
    prop_query = ",".join(props)
    if contact_id:
        return _request(
            "GET",
            f"/crm/v3/objects/contacts/{contact_id}",
            access_token,
            params={"properties": prop_query},
        )
    if not email:
        raise HubSpotAPIError("contact_id or email is required")
    search = _request(
        "POST",
        "/crm/v3/objects/contacts/search",
        access_token,
        json_body={
            "filterGroups": [
                {
                    "filters": [
                        {
                            "propertyName": "email",
                            "operator": "EQ",
                            "value": email.strip(),
                        }
                    ]
                }
            ],
            "properties": props,
            "limit": 1,
        },
    )
    results = search.get("results") or []
    if not results:
        raise HubSpotAPIError(f"No contact found for email", status_code=404)
    return results[0]


def update_contact(
    access_token: str,
    contact_id: str,
    properties: dict[str, Any],
) -> dict[str, Any]:
    if not contact_id:
        raise HubSpotAPIError("contact_id is required")
    if not properties:
        raise HubSpotAPIError("properties are required")
    return _request(
        "PATCH",
        f"/crm/v3/objects/contacts/{contact_id}",
        access_token,
        json_body={"properties": {str(k): _as_text(v) for k, v in properties.items()}},
    )


def create_note(
    access_token: str,
    *,
    body: str,
    contact_id: str | None = None,
    deal_id: str | None = None,
    company_id: str | None = None,
) -> dict[str, Any]:
    if not body.strip():
        raise HubSpotAPIError("note body is required")
    if not contact_id and not deal_id and not company_id:
        raise HubSpotAPIError("contact_id, deal_id or company_id is required for note association")
    note = _request(
        "POST",
        "/crm/v3/objects/notes",
        access_token,
        json_body={
            "properties": {
                "hs_note_body": body.strip(),
                "hs_timestamp": str(int(time.time() * 1000)),
            }
        },
    )
    note_id = note.get("id")
    if not note_id:
        return note
    if contact_id:
        _associate(access_token, from_type="notes", from_id=str(note_id), to_type="contacts", to_id=contact_id)
    if deal_id:
        _associate(access_token, from_type="notes", from_id=str(note_id), to_type="deals", to_id=deal_id)
    if company_id:
        _associate(access_token, from_type="notes", from_id=str(note_id), to_type="companies", to_id=company_id)
    return note


# HubSpot's own number for the link from a task to a company.
_TASK_TO_COMPANY = 192


def create_task(access_token: str, *, company_id: str, subject: str, body: str, due_at: str, owner_id: str) -> dict[str, Any]:
    """A task for one person about one company. Made and linked in one request, so a task without its company can't be left behind."""
    if not all(str(v or "").strip() for v in (company_id, subject, due_at, owner_id)):
        raise HubSpotAPIError("company_id, subject, due_at and owner_id are required for a task")
    return _request("POST", "/crm/v3/objects/tasks", access_token, json_body={
        "properties": {"hs_task_subject": subject.strip(), "hs_task_body": str(body or "").strip(), "hs_timestamp": str(due_at).strip(),
                       "hs_task_status": "NOT_STARTED", "hs_task_type": "TODO", "hubspot_owner_id": str(owner_id).strip()},
        "associations": [{"to": {"id": str(company_id).strip()}, "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": _TASK_TO_COMPANY}]}],
    })


def get_task(access_token: str, task_id: str) -> dict[str, Any]:
    if not str(task_id or "").strip():
        raise HubSpotAPIError("task_id is required")
    return _request("GET", f"/crm/v3/objects/tasks/{task_id}", access_token,
                    params={"properties": "hs_task_subject,hs_task_body,hs_timestamp,hs_task_status,hubspot_owner_id", "associations": "companies"})


def _associate(
    access_token: str,
    *,
    from_type: str,
    from_id: str,
    to_type: str,
    to_id: str,
) -> dict[str, Any]:
    return create_association(
        access_token,
        from_type=from_type,
        from_id=from_id,
        to_type=to_type,
        to_id=to_id,
    )


def create_association(
    access_token: str,
    *,
    from_type: str,
    from_id: str,
    to_type: str,
    to_id: str,
) -> dict[str, Any]:
    """Associate two CRM objects — PUT /crm/v4/objects/.../associations/default/..."""
    if not from_type or not from_id or not to_type or not to_id:
        raise HubSpotAPIError("from_type, from_id, to_type, and to_id are required")
    ft = str(from_type).strip().lower()
    tt = str(to_type).strip().lower()
    # Accept singular catalog names (contact) and HubSpot object plurals (contacts).
    aliases = {
        "contact": "contacts",
        "company": "companies",
        "deal": "deals",
        "ticket": "tickets",
        "note": "notes",
    }
    ft = aliases.get(ft, ft)
    tt = aliases.get(tt, tt)
    return _request(
        "PUT",
        f"/crm/v4/objects/{ft}/{from_id}/associations/default/{tt}/{to_id}",
        access_token,
    )


def update_deal_stage(
    access_token: str,
    deal_id: str,
    dealstage: str,
) -> dict[str, Any]:
    if not deal_id:
        raise HubSpotAPIError("deal_id is required")
    if not dealstage:
        raise HubSpotAPIError("dealstage is required")
    return update_deal(access_token, deal_id, {"dealstage": dealstage})


def create_contact(access_token: str, properties: dict[str, Any]) -> dict[str, Any]:
    if not properties:
        raise HubSpotAPIError("properties are required")
    return _request(
        "POST",
        "/crm/v3/objects/contacts",
        access_token,
        json_body={"properties": {str(k): _as_text(v) for k, v in properties.items()}},
    )


def search_contacts(
    access_token: str,
    *,
    filter_groups: list[dict[str, Any]] | None = None,
    properties: list[str] | None = None,
    limit: int = 10,
    request_timeout: float | None = None,
) -> dict[str, Any]:
    if not filter_groups:
        raise HubSpotAPIError("filter_groups is required for contact search")
    lim = min(max(int(limit), 1), 100)
    props = properties or ["email", "firstname", "lastname", "company"]
    policy = {"retries":0,"request_timeout":min(request_timeout,TIMEOUT_SEC)} if request_timeout is not None else {}
    return _request(
        "POST",
        "/crm/v3/objects/contacts/search",
        access_token,
        json_body={
            "filterGroups": filter_groups,
            "properties": props,
            "limit": lim,
        },
        **policy,
    )


def list_contacts(
    access_token: str,
    *,
    properties: list[str] | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """List recent CRM contacts (no search filter required)."""
    lim = min(max(int(limit), 1), 100)
    props = properties or ["email", "firstname", "lastname", "company"]
    return _request(
        "GET",
        "/crm/v3/objects/contacts",
        access_token,
        params={"limit": lim, "properties": ",".join(props)},
    )


def get_deal(
    access_token: str,
    deal_id: str,
    *,
    properties: list[str] | None = None,
) -> dict[str, Any]:
    if not deal_id:
        raise HubSpotAPIError("deal_id is required")
    props = properties or ["dealname", "dealstage", "amount", "closedate", "pipeline"]
    prop_query = ",".join(props)
    return _request(
        "GET",
        f"/crm/v3/objects/deals/{deal_id}",
        access_token,
        params={"properties": prop_query},
    )


def create_deal(
    access_token: str,
    properties: dict[str, Any],
    *,
    contact_id: str | None = None,
) -> dict[str, Any]:
    if not properties:
        raise HubSpotAPIError("properties are required")
    body: dict[str, Any] = {"properties": {str(k): _as_text(v) for k, v in properties.items()}}
    if contact_id is not None:
        contact = str(contact_id).strip()
        if not (contact.isascii() and contact.isdecimal() and int(contact) > 0):
            raise HubSpotAPIError("contact_id must be a positive HubSpot object ID")
        # HubSpot-defined, directional Deal → Contact association (type 3).
        # Include it in the create itself; never strand a deal between two writes.
        body["associations"] = [{
            "to": {"id": contact},
            "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 3}],
        }]
    # The provider may commit before a timeout or error response. Only readback
    # may resolve that ambiguity; retransmitting a create can duplicate it.
    return _request("POST", "/crm/v3/objects/deals", access_token, json_body=body, retries=0)


def update_deal(access_token: str, deal_id: str, properties: dict[str, Any]) -> dict[str, Any]:
    if not deal_id:
        raise HubSpotAPIError("deal_id is required")
    if not properties:
        raise HubSpotAPIError("properties are required")
    # The Core receipt/recovery fence owns reconciliation of an uncertain
    # mutation. A provider may apply this PATCH before losing its response;
    # retrying inside the connector would bypass the single-dispatch guard.
    return _request(
        "PATCH",
        f"/crm/v3/objects/deals/{deal_id}",
        access_token,
        json_body={"properties": {str(k): _as_text(v) for k, v in properties.items()}},
        retries=0,
    )


def delete_contact(access_token: str, contact_id: str) -> dict[str, Any]:
    if not contact_id:
        raise HubSpotAPIError("contact_id is required")
    return _request("DELETE", f"/crm/v3/objects/contacts/{contact_id}", access_token)


def delete_deal(access_token: str, deal_id: str) -> dict[str, Any]:
    if not deal_id:
        raise HubSpotAPIError("deal_id is required")
    return _request("DELETE", f"/crm/v3/objects/deals/{deal_id}", access_token)


def delete_note(access_token: str, note_id: str) -> dict[str, Any]:
    if not note_id:
        raise HubSpotAPIError("note_id is required")
    return _request("DELETE", f"/crm/v3/objects/notes/{note_id}", access_token)


def add_contact_to_list(access_token: str, list_id: str, contact_id: str) -> dict[str, Any]:
    if not list_id or not contact_id:
        raise HubSpotAPIError("list_id and contact_id are required")
    return _request(
        "PUT",
        f"/crm/v3/lists/{list_id}/memberships/add",
        access_token,
        json_body=[str(contact_id)],
    )


def get_list(access_token: str, list_id: str) -> dict[str, Any]:
    """Fetch a HubSpot CRM list by ILS id (GET /crm/v3/lists/{listId})."""
    if not list_id:
        raise HubSpotAPIError("list_id is required")
    return _request("GET", f"/crm/v3/lists/{list_id}", access_token)


def get_list_memberships(
    access_token: str,
    list_id: str,
    *,
    limit: int = 100,
) -> dict[str, Any]:
    """Fetch list memberships (GET /crm/v3/lists/{listId}/memberships).

    Response may include ``total`` plus a page of ``results`` with ``recordId``.
    """
    if not list_id:
        raise HubSpotAPIError("list_id is required")
    lim = min(max(int(limit), 1), 250)
    return _request(
        "GET",
        f"/crm/v3/lists/{list_id}/memberships",
        access_token,
        params={"limit": lim},
    )


# HubSpot ILS accepts MANUAL / DYNAMIC / SNAPSHOT. Models often send Salesforce
# "static" or "standard" here; DYNAMIC without filterBranch is a 400.
_HUBSPOT_LIST_PROCESSING_ALIASES = {
    "static": "MANUAL",
    "standard": "MANUAL",
    "default": "MANUAL",
    "defaults": "MANUAL",
    "manual": "MANUAL",
    "snapshot": "SNAPSHOT",
    "dynamic": "DYNAMIC",
    "active": "DYNAMIC",
}


def normalize_hubspot_list_processing_type(
    value: str | None,
    *,
    has_filter_branch: bool = False,
) -> str:
    """Map lookalike list types onto HubSpot ILS processingType."""
    raw = str(value or "MANUAL").strip()
    mapped = _HUBSPOT_LIST_PROCESSING_ALIASES.get(raw.lower(), raw.upper())
    if mapped not in {"MANUAL", "DYNAMIC", "SNAPSHOT"}:
        mapped = "MANUAL"
    if mapped == "DYNAMIC" and not has_filter_branch:
        return "MANUAL"
    return mapped


def create_list(
    access_token: str,
    name: str,
    *,
    object_type_id: str = "0-1",
    processing_type: str = "MANUAL",
) -> dict[str, Any]:
    """Create a HubSpot CRM list (contacts by default: objectTypeId 0-1)."""
    if not name or not str(name).strip():
        raise HubSpotAPIError("name is required")
    processing = normalize_hubspot_list_processing_type(processing_type)
    return _request(
        "POST",
        "/crm/v3/lists",
        access_token,
        json_body={
            "name": str(name).strip()[:100],
            "objectTypeId": str(object_type_id or "0-1"),
            "processingType": processing,
        },
    )


def search_crm_objects(
    access_token: str,
    object_type: str,
    *,
    properties: list[str],
    since_ms: int | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Search CRM objects (e.g. notes, emails) changed since ``since_ms``, oldest change first.

    Results are sorted ASCENDING by ``hs_lastmodifieddate`` and the ``paging.next.after``
    token is followed until ``limit`` records are collected, so a caller can advance an
    incremental cursor to the last record it processed and resume from there next run.
    """
    if not object_type:
        raise HubSpotAPIError("object_type is required")
    filter_groups: list[dict[str, Any]] | None = None
    if since_ms is not None:
        filter_groups = [
            {
                "filters": [
                    {
                        "propertyName": "hs_lastmodifieddate",
                        "operator": "GTE",
                        "value": str(int(since_ms)),
                    }
                ]
            }
        ]
    payload = search_crm_objects_all(
        access_token,
        object_type,
        filter_groups=filter_groups,
        properties=properties,
        sorts=[{"propertyName": "hs_lastmodifieddate", "direction": "ASCENDING"}],
        max_records=max(int(limit), 1),
        page_size=100,
    )
    return [dict(r) for r in (payload.get("results") or []) if isinstance(r, dict)]


def list_notes_since(
    access_token: str,
    *,
    since_ms: int | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    return search_crm_objects(
        access_token,
        "notes",
        properties=["hs_note_body", "hs_timestamp", "hs_lastmodifieddate"],
        since_ms=since_ms,
        limit=limit,
    )


def list_emails_since(
    access_token: str,
    *,
    since_ms: int | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    return search_crm_objects(
        access_token,
        "emails",
        properties=[
            "hs_email_subject",
            "hs_email_text",
            "hs_timestamp",
            "hs_lastmodifieddate",
            "hs_email_direction",
            "hs_email_from_email",
        ],
        since_ms=since_ms,
        limit=limit,
    )


def email_company_associations(access_token: str, email_ids: list[str]) -> dict[str, list[str]]:
    """Map email ids to associated company ids (associations v4 batch read)."""
    ids = [str(i) for i in email_ids if str(i)][:100]
    if not ids:
        return {}
    data = _request(
        "POST",
        "/crm/v4/associations/emails/companies/batch/read",
        access_token,
        json_body={"inputs": [{"id": i} for i in ids]},
    )
    out: dict[str, list[str]] = {}
    for row in (data or {}).get("results") or []:
        src = str((row.get("from") or {}).get("id") or "")
        out[src] = [str(t.get("toObjectId")) for t in row.get("to") or [] if t.get("toObjectId") is not None]
    return out


def get_email(access_token: str, email_id: str) -> dict[str, Any]:
    return _request(
        "GET",
        f"/crm/v3/objects/emails/{email_id}",
        access_token,
        params={
            "properties": "hs_email_subject,hs_email_text,hs_timestamp,hs_email_direction,hs_email_from_email",
        },
    )


def enroll_contact_in_sequence(
    access_token: str,
    *,
    contact_id: str,
    sequence_id: str,
    sender_email: str | None = None,
) -> dict[str, Any]:
    if not contact_id or not sequence_id:
        raise HubSpotAPIError("contact_id and sequence_id are required")
    body: dict[str, Any] = {
        "contactId": contact_id,
        "sequenceId": sequence_id,
    }
    if sender_email:
        body["senderEmail"] = sender_email.strip()
    return _request(
        "POST",
        "/automation/v4/sequences/enrollments",
        access_token,
        json_body=body,
    )


def search_companies(
    access_token: str,
    *,
    filter_groups: list[dict[str, Any]] | None = None,
    properties: list[str] | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    if not filter_groups:
        raise HubSpotAPIError("filter_groups is required for company search")
    lim = min(max(int(limit), 1), 100)
    props = properties or ["name", "domain", "city", "industry"]
    return _request(
        "POST",
        "/crm/v3/objects/companies/search",
        access_token,
        json_body={
            "filterGroups": filter_groups,
            "properties": props,
            "limit": lim,
        },
    )


def list_companies(
    access_token: str,
    *,
    properties: list[str] | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """List recent CRM companies (no search filter required)."""
    lim = min(max(int(limit), 1), 100)
    props = properties or ["name", "domain", "city", "industry"]
    return _request(
        "GET",
        "/crm/v3/objects/companies",
        access_token,
        params={"limit": lim, "properties": ",".join(props)},
    )


def list_tickets(
    access_token: str,
    *,
    properties: list[str] | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """List recent CRM tickets (no search filter required)."""
    lim = min(max(int(limit), 1), 100)
    props = properties or ["subject", "content", "hs_pipeline_stage", "hs_ticket_priority"]
    return _request(
        "GET",
        "/crm/v3/objects/tickets",
        access_token,
        params={"limit": lim, "properties": ",".join(props)},
    )


def list_deal_pipelines(access_token: str, *, request_timeout: float | None = None) -> dict[str, Any]:
    policy = {"retries":0,"request_timeout":min(request_timeout,TIMEOUT_SEC)} if request_timeout is not None else {}
    return _request("GET", "/crm/v3/pipelines/deals", access_token, **policy)


def create_ticket(access_token: str, properties: dict[str, Any]) -> dict[str, Any]:
    if not properties:
        raise HubSpotAPIError("properties are required")
    return _request(
        "POST",
        "/crm/v3/objects/tickets",
        access_token,
        json_body={"properties": {str(k): _as_text(v) for k, v in properties.items()}},
    )


def search_deals(
    access_token: str,
    *,
    filter_groups: list[dict[str, Any]] | None = None,
    properties: list[str] | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    if not filter_groups:
        raise HubSpotAPIError("filter_groups is required for deal search")
    lim = min(max(int(limit), 1), 100)
    props = properties or ["dealname", "dealstage", "amount", "closedate", "pipeline"]
    return _request(
        "POST",
        "/crm/v3/objects/deals/search",
        access_token,
        json_body={"filterGroups": filter_groups, "properties": props, "limit": lim},
    )


def list_deals(
    access_token: str,
    *,
    properties: list[str] | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    lim = min(max(int(limit), 1), 100)
    props = properties or ["dealname", "dealstage", "amount", "closedate", "pipeline"]
    return _request(
        "GET",
        "/crm/v3/objects/deals",
        access_token,
        params={"limit": lim, "properties": ",".join(props)},
    )


def get_company(
    access_token: str,
    *,
    company_id: str | None = None,
    domain: str | None = None,
    properties: list[str] | None = None,
) -> dict[str, Any]:
    props = properties or ["name", "domain", "city", "industry", "phone"]
    if company_id:
        return _request(
            "GET",
            f"/crm/v3/objects/companies/{company_id}",
            access_token,
            params={"properties": ",".join(props)},
        )
    if domain:
        search = search_companies(
            access_token,
            filter_groups=[
                {
                    "filters": [
                        {"propertyName": "domain", "operator": "EQ", "value": domain.strip()},
                    ]
                }
            ],
            properties=props,
            limit=1,
        )
        results = search.get("results") or []
        if not results:
            raise HubSpotAPIError("No company found for domain", status_code=404)
        return results[0]
    raise HubSpotAPIError("company_id or domain is required")


def search_tickets(
    access_token: str,
    *,
    filter_groups: list[dict[str, Any]] | None = None,
    properties: list[str] | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    if not filter_groups:
        raise HubSpotAPIError("filter_groups is required for ticket search")
    lim = min(max(int(limit), 1), 100)
    props = properties or ["subject", "content", "hs_pipeline_stage", "hs_ticket_priority"]
    return _request(
        "POST",
        "/crm/v3/objects/tickets/search",
        access_token,
        json_body={"filterGroups": filter_groups, "properties": props, "limit": lim},
    )


def create_company(access_token: str, properties: dict[str, Any]) -> dict[str, Any]:
    """Create a company — POST /crm/v3/objects/companies (Batch 1b)."""
    if not properties:
        raise HubSpotAPIError("properties are required")
    return _request(
        "POST",
        "/crm/v3/objects/companies",
        access_token,
        json_body={"properties": {str(k): _as_text(v) for k, v in properties.items()}},
    )


def list_owners(
    access_token: str,
    *,
    limit: int = 100,
    archived: bool = False,
) -> dict[str, Any]:
    """List CRM owners — GET /crm/v3/owners (Batch 1b)."""
    lim = min(max(int(limit), 1), 500)
    return _request(
        "GET",
        "/crm/v3/owners",
        access_token,
        params={"limit": lim, "archived": str(archived).lower()},
    )


def get_ticket(
    access_token: str,
    ticket_id: str,
    *,
    properties: list[str] | None = None,
) -> dict[str, Any]:
    """Get a ticket — GET /crm/v3/objects/tickets/{id} (Batch 1b)."""
    if not ticket_id:
        raise HubSpotAPIError("ticket_id is required")
    props = properties or ["subject", "content", "hs_pipeline_stage", "hs_ticket_priority"]
    return _request(
        "GET",
        f"/crm/v3/objects/tickets/{ticket_id}",
        access_token,
        params={"properties": ",".join(props)},
    )


def list_marketing_emails(
    access_token: str,
    *,
    limit: int = 25,
) -> dict[str, Any]:
    """List marketing emails (HubSpot Marketing Hub) — used as campaign inventory."""
    lim = min(max(int(limit), 1), 100)
    return _request(
        "GET",
        "/marketing/v3/emails",
        access_token,
        params={"limit": lim},
    )


def update_marketing_email(
    access_token: str,
    email_id: str,
    properties: dict[str, Any],
) -> dict[str, Any]:
    """Patch a marketing email/campaign record."""
    if not email_id:
        raise HubSpotAPIError("email_id is required")
    if not isinstance(properties, dict) or not properties:
        raise HubSpotAPIError("properties object is required")
    return _request(
        "PATCH",
        f"/marketing/v3/emails/{email_id}",
        access_token,
        json_body=properties,
    )


# ---------------------------------------------------------------------------
# Evidence reads (paginated search, meetings, email engagements, associations)
# ---------------------------------------------------------------------------

_OBJECT_ALIASES = {
    "contact": "contacts",
    "company": "companies",
    "deal": "deals",
    "ticket": "tickets",
    "note": "notes",
    "meeting": "meetings",
    "email": "emails",
}

MEETING_PROPERTIES = [
    "hs_meeting_title",
    "hs_meeting_start_time",
    "hs_meeting_end_time",
    "hs_meeting_outcome",
    "hs_timestamp",
    "hs_createdate",
    "hubspot_owner_id",
]

EMAIL_ENGAGEMENT_PROPERTIES = [
    "hs_email_direction",
    "hs_timestamp",
    "hs_email_status",
    "hs_email_subject",
    "hs_createdate",
]


def _object_plural(object_type: str) -> str:
    key = str(object_type or "").strip().lower()
    return _OBJECT_ALIASES.get(key, key)


def search_crm_objects_page(
    access_token: str,
    object_type: str,
    *,
    filter_groups: list[dict[str, Any]] | None = None,
    properties: list[str] | None = None,
    sorts: list[dict[str, Any]] | None = None,
    limit: int = 100,
    after: str | None = None,
) -> dict[str, Any]:
    """One page of POST /crm/v3/objects/{type}/search, returning the raw payload (incl. ``paging``)."""
    if not object_type:
        raise HubSpotAPIError("object_type is required")
    body: dict[str, Any] = {"limit": min(max(int(limit), 1), 100)}
    if filter_groups:
        body["filterGroups"] = filter_groups
    if properties:
        body["properties"] = properties
    if sorts:
        body["sorts"] = sorts
    if after:
        body["after"] = str(after)
    return _request(
        "POST",
        f"/crm/v3/objects/{_object_plural(object_type)}/search",
        access_token,
        json_body=body,
    )


def list_archived_objects(
    access_token: str,
    object_type: str,
    *,
    after: str | None = None,
    max_records: int = 100,
) -> tuple[list[dict[str, Any]], str | None]:
    """Archived records — GET /crm/v3/objects/{type}?archived=true, following ``paging.next.after``.

    The search API never returns archived records, so this listing is the only place the
    archive shows up. Returns ``(records, next_after)``; ``next_after`` is None once the
    listing is exhausted.
    """
    if not object_type:
        raise HubSpotAPIError("object_type is required")
    cap = max(int(max_records), 1)
    results: list[dict[str, Any]] = []
    cursor = str(after) if after else None
    while len(results) < cap:
        params: dict[str, Any] = {"archived": "true", "limit": min(100, cap - len(results))}
        if cursor:
            params["after"] = cursor
        page = _request("GET", f"/crm/v3/objects/{_object_plural(object_type)}", access_token, params=params)
        for row in page.get("results") or []:
            if isinstance(row, dict):
                results.append(dict(row))
        nxt = ((page.get("paging") or {}).get("next") or {}).get("after")
        cursor = str(nxt) if nxt else None
        if not cursor:
            break
    return results, cursor


CRM_OBJECT_PRESENT = "present"
CRM_OBJECT_ARCHIVED = "archived"
CRM_OBJECT_DELETED = "deleted"


def _read_crm_object(access_token: str, object_type: str, object_id: str, *, archived: bool) -> dict[str, Any] | None:
    params: dict[str, Any] = {"properties": "hs_object_id"}
    if archived:
        params["archived"] = "true"
    try:
        data = _request(
            "GET", f"/crm/v3/objects/{_object_plural(object_type)}/{object_id}", access_token, params=params
        )
    except HubSpotAPIError as exc:
        if exc.status_code == 404:
            return None
        raise
    if not isinstance(data, dict) or not data.get("id"):
        raise HubSpotAPIError(f"HubSpot {object_type} {object_id}: malformed response")
    return data


def crm_object_state(access_token: str, object_type: str, object_id: str) -> str:
    """``present``, ``archived`` (in the recycle bin, restorable) or ``deleted`` (gone for good).

    GET /crm/v3/objects/{type}/{id} answers 404 for an archived record as well as for a
    permanently (or GDPR) deleted one, so a 404 alone cannot tell them apart. The record
    is read again with ``archived=true``: found there means archived (still restorable,
    excluded from retrieval only); 404 on both reads means deleted. Any other error
    raises, so an auth, scope or rate-limit failure is never read as a deletion.
    """
    if not object_type or not object_id:
        raise HubSpotAPIError("object_type and object_id are required")
    live = _read_crm_object(access_token, object_type, object_id, archived=False)
    if live is not None:
        return CRM_OBJECT_ARCHIVED if live.get("archived") is True else CRM_OBJECT_PRESENT
    archived = _read_crm_object(access_token, object_type, object_id, archived=True)
    if archived is not None:
        return CRM_OBJECT_ARCHIVED
    return CRM_OBJECT_DELETED


def crm_object_is_gone(access_token: str, object_type: str, object_id: str) -> bool:
    """True only when HubSpot confirms the record is permanently deleted (not archived)."""
    return crm_object_state(access_token, object_type, object_id) == CRM_OBJECT_DELETED


def search_crm_objects_all(
    access_token: str,
    object_type: str,
    *,
    filter_groups: list[dict[str, Any]] | None = None,
    properties: list[str] | None = None,
    sorts: list[dict[str, Any]] | None = None,
    max_records: int = 2000,
    page_size: int = 100,
    after: str | None = None,
) -> dict[str, Any]:
    """Follow the ``paging.next.after`` cursor until exhausted or ``max_records`` is reached.

    Returns ``{"results": [...], "total": int|None, "pages": int, "truncated": bool}``.
    ``truncated`` is True only when more rows exist beyond ``max_records``; ``after`` then says where they begin.
    """
    cap = max(int(max_records), 1)
    results: list[dict[str, Any]] = []
    total: int | None = None
    pages = 0
    truncated = False
    following: dict[str, str] = {}
    while True:
        page = search_crm_objects_page(
            access_token,
            object_type,
            filter_groups=filter_groups,
            properties=properties,
            sorts=sorts,
            limit=min(page_size, cap - len(results)) or 1,
            after=after,
        )
        pages += 1
        if total is None and isinstance(page.get("total"), int):
            total = int(page["total"])
        for row in page.get("results") or []:
            if isinstance(row, dict):
                results.append(dict(row))
        nxt = ((page.get("paging") or {}).get("next") or {}).get("after")
        if not nxt:
            break
        if len(results) >= cap:
            truncated, following = True, {"after": str(nxt)}
            break
        after = str(nxt)
    if len(results) > cap:
        results = results[:cap]
        truncated, following = True, {}  # The cursor is past some that were dropped.
    return {"results": results, "total": total, "pages": pages, "truncated": truncated, **following}


def batch_read_deals(
    access_token: str,
    deal_ids: tuple[str, ...],
    *,
    properties: list[str],
    request_timeout: float | None = None,
) -> dict[str, dict[str, Any]] | None:
    """Bounded native read only; a partial or ambiguous response is not evidence."""
    if (not isinstance(deal_ids,tuple) or not 1 <= len(deal_ids) <= 100
            or any(not isinstance(key,str) or not 0 < len(key) <= 30
                   or not key.isascii() or not key.isdecimal() or key.startswith("0") for key in deal_ids)
            or len(set(deal_ids)) != len(deal_ids)):
        return None
    policy = {"retries":0,"request_timeout":min(request_timeout,TIMEOUT_SEC)} if request_timeout is not None else {}
    result = _request("POST","/crm/v3/objects/0-3/batch/read",access_token,
                      json_body={"inputs":[{"id":key} for key in deal_ids],"properties":properties},**policy)
    if (not isinstance(result,dict) or result.get("status")!="COMPLETE"
            or result.get("errors") or (type(result.get("numErrors",0)) is not int or result.get("numErrors",0)!=0)
            or not isinstance(result.get("results"),list)):
        return None
    exact = set(deal_ids)
    found = {}
    for row in result["results"]:
        if not isinstance(row,dict) or not isinstance(row.get("id"),str) or row["id"] not in exact:
            return None
        key = row["id"]
        if key in found or row.get("archived") is not False or not isinstance(row.get("properties"),dict):
            return None
        found[key] = row
    return {key:found[key] for key in deal_ids} if set(found)==exact else None


def get_crm_object(
    access_token: str,
    object_type: str,
    object_id: str,
    *,
    properties: list[str] | None = None,
    associations: list[str] | None = None,
) -> dict[str, Any]:
    """GET /crm/v3/objects/{type}/{id} with optional properties and associations."""
    if not object_id:
        raise HubSpotAPIError("object_id is required")
    params: dict[str, Any] = {}
    if properties:
        params["properties"] = ",".join(properties)
    if associations:
        params["associations"] = ",".join(_object_plural(a) for a in associations)
    return _request(
        "GET",
        f"/crm/v3/objects/{_object_plural(object_type)}/{object_id}",
        access_token,
        params=params or None,
    )


def list_associations(
    access_token: str,
    *,
    from_type: str,
    from_id: str,
    to_type: str,
    limit: int = 500,
) -> dict[str, Any]:
    """Read associations — GET /crm/v4/objects/{from}/{id}/associations/{to} (follows paging)."""
    if not from_type or not from_id or not to_type:
        raise HubSpotAPIError("from_type, from_id and to_type are required")
    ft = _object_plural(from_type)
    tt = _object_plural(to_type)
    results: list[dict[str, Any]] = []
    after: str | None = None
    while True:
        params: dict[str, Any] = {"limit": min(max(int(limit), 1), 500)}
        if after:
            params["after"] = after
        page = _request(
            "GET",
            f"/crm/v4/objects/{ft}/{from_id}/associations/{tt}",
            access_token,
            params=params,
        )
        for row in page.get("results") or []:
            if isinstance(row, dict):
                results.append(dict(row))
        nxt = ((page.get("paging") or {}).get("next") or {}).get("after")
        if not nxt or len(results) >= 5000:
            break
        after = str(nxt)
    ids = [str(r.get("toObjectId")) for r in results if r.get("toObjectId") is not None]
    return {"results": results, "ids": ids}


def search_meetings(
    access_token: str,
    *,
    filter_groups: list[dict[str, Any]] | None = None,
    properties: list[str] | None = None,
    max_records: int = 200,
) -> dict[str, Any]:
    """Search meeting engagements — POST /crm/v3/objects/meetings/search (paginated)."""
    return search_crm_objects_all(
        access_token,
        "meetings",
        filter_groups=filter_groups,
        properties=properties or MEETING_PROPERTIES,
        sorts=[{"propertyName": "hs_meeting_start_time", "direction": "DESCENDING"}],
        max_records=max_records,
    )


def get_meeting(
    access_token: str,
    meeting_id: str,
    *,
    properties: list[str] | None = None,
) -> dict[str, Any]:
    """Get a meeting with contact/deal/company associations."""
    return get_crm_object(
        access_token,
        "meetings",
        meeting_id,
        properties=properties or MEETING_PROPERTIES,
        associations=["contacts", "deals", "companies"],
    )


def association_filter_group(to_object_type: str, object_id: str) -> dict[str, Any]:
    """Filter group matching engagements associated to a CRM record (``associations.contact``)."""
    singular = {v: k for k, v in _OBJECT_ALIASES.items()}.get(
        _object_plural(to_object_type), str(to_object_type).rstrip("s")
    )
    return {
        "filters": [
            {"propertyName": f"associations.{singular}", "operator": "EQ", "value": str(object_id)}
        ]
    }


def search_contact_emails(
    access_token: str,
    contact_id: str,
    *,
    since_ms: int | None = None,
    max_records: int = 500,
) -> dict[str, Any]:
    """Email engagements associated to a contact (direction, timestamp, status)."""
    if not contact_id:
        raise HubSpotAPIError("contact_id is required")
    group = association_filter_group("contacts", contact_id)
    if since_ms is not None:
        group["filters"].append(
            {"propertyName": "hs_timestamp", "operator": "GTE", "value": str(int(since_ms))}
        )
    return search_crm_objects_all(
        access_token,
        "emails",
        filter_groups=[group],
        properties=EMAIL_ENGAGEMENT_PROPERTIES,
        sorts=[{"propertyName": "hs_timestamp", "direction": "ASCENDING"}],
        max_records=max_records,
    )


def update_company(access_token: str, company_id: str, properties: dict[str, Any]) -> dict[str, Any]:
    """Update a company — PATCH /crm/v3/objects/companies/{id}."""
    if not company_id:
        raise HubSpotAPIError("company_id is required")
    if not properties:
        raise HubSpotAPIError("properties are required")
    return _request(
        "PATCH",
        f"/crm/v3/objects/companies/{company_id}",
        access_token,
        json_body={"properties": {str(k): _as_text(v) for k, v in properties.items()}},
    )


def list_sequence_enrollments(access_token: str, contact_id: str) -> dict[str, Any]:
    """Sequence enrollment status for a contact — GET /automation/v4/sequences/enrollments/contact/{id}.

    Requires the ``automation.sequences.enrollments.read`` scope; callers should treat
    a 403/404 as "source could not tell" rather than "not enrolled".
    """
    if not contact_id:
        raise HubSpotAPIError("contact_id is required")
    return _request(
        "GET",
        f"/automation/v4/sequences/enrollments/contact/{contact_id}",
        access_token,
    )
