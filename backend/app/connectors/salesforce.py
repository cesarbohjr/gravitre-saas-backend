"""Salesforce REST API client (STA-31 / v2).

v1: leads.get/update, opportunities.create/update_stage, accounts.get, tasks.create
v2: leads.create/search, opportunities.get/update, accounts.create/update
"""
from __future__ import annotations

import re
import time
from typing import Any

import httpx

from app.connectors.resend import may_send_again, spread

DEFAULT_API_VERSION = "v59.0"
TIMEOUT_SEC = 30.0
MAX_RETRIES = 2
RETRY_BACKOFF_SEC = 1.0


class SalesforceAPIError(Exception):
    def __init__(self, message: str, *, status_code: int | None = None, details: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.details = details


def _api_base(instance_url: str, api_version: str = DEFAULT_API_VERSION) -> str:
    return f"{instance_url.rstrip('/')}/services/data/{api_version}"


def _request(
    method: str,
    instance_url: str,
    access_token: str,
    path: str,
    *,
    json_body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    api_version: str = DEFAULT_API_VERSION,
    retries: int = MAX_RETRIES,
) -> dict[str, Any]:
    url = f"{_api_base(instance_url, api_version)}{path}"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            with httpx.Client(timeout=TIMEOUT_SEC) as client:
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
                raise SalesforceAPIError(
                    f"Salesforce API {response.status_code}: {path}",
                    status_code=response.status_code,
                    details=detail,
                )
            if response.status_code == 204 or not response.text:
                return {}
            return response.json()
        except SalesforceAPIError:
            raise
        except httpx.TimeoutException as exc:
            last_error = exc
            if attempt < retries and may_send_again(method, path, error=exc):
                time.sleep(spread(RETRY_BACKOFF_SEC * (attempt + 1)))
                continue
            raise SalesforceAPIError("Salesforce API timeout") from exc
        except httpx.HTTPError as exc:
            last_error = exc
            if attempt < retries and may_send_again(method, path, error=exc):
                time.sleep(spread(RETRY_BACKOFF_SEC * (attempt + 1)))
                continue
            raise SalesforceAPIError(str(exc)) from exc
    raise SalesforceAPIError(str(last_error or "Salesforce request failed"))


def describe_fields(
    instance_url: str, access_token: str, object_type: str, *, api_version: str = DEFAULT_API_VERSION,
) -> list[dict[str, Any]]:
    """Every field this connection can see on a record type, custom fields included."""
    data = _request("GET", instance_url, access_token, f"/sobjects/{object_type}/describe", api_version=api_version)
    return [row for row in data.get("fields") or [] if isinstance(row, dict)]


def get_lead(
    instance_url: str,
    access_token: str,
    lead_id: str,
    *,
    fields: list[str] | None = None,
    api_version: str = DEFAULT_API_VERSION,
) -> dict[str, Any]:
    params = {}
    if fields:
        params["fields"] = ",".join(fields)
    return _request(
        "GET",
        instance_url,
        access_token,
        f"/sobjects/Lead/{lead_id}",
        params=params or None,
        api_version=api_version,
    )


def update_lead(
    instance_url: str,
    access_token: str,
    lead_id: str,
    fields: dict[str, Any],
    *,
    api_version: str = DEFAULT_API_VERSION,
) -> dict[str, Any]:
    return _request(
        "PATCH",
        instance_url,
        access_token,
        f"/sobjects/Lead/{lead_id}",
        json_body=fields,
        api_version=api_version,
    )


def get_account(
    instance_url: str,
    access_token: str,
    account_id: str,
    *,
    fields: list[str] | None = None,
    api_version: str = DEFAULT_API_VERSION,
) -> dict[str, Any]:
    params = {}
    if fields:
        params["fields"] = ",".join(fields)
    return _request(
        "GET",
        instance_url,
        access_token,
        f"/sobjects/Account/{account_id}",
        params=params or None,
        api_version=api_version,
    )


def create_opportunity(
    instance_url: str,
    access_token: str,
    fields: dict[str, Any],
    *,
    api_version: str = DEFAULT_API_VERSION,
) -> dict[str, Any]:
    # Opportunity mutations can commit before the provider response arrives.
    # Leave ambiguous outcomes to Core's fenced reconciliation, never resend
    # inside the connector under the same approved action.
    return _request(
        "POST",
        instance_url,
        access_token,
        "/sobjects/Opportunity",
        json_body=fields,
        api_version=api_version,
        retries=0,
    )


def update_opportunity_stage(
    instance_url: str,
    access_token: str,
    opportunity_id: str,
    stage_name: str,
    *,
    api_version: str = DEFAULT_API_VERSION,
) -> dict[str, Any]:
    return update_opportunity(
        instance_url, access_token, opportunity_id, {"StageName": stage_name},
        api_version=api_version,
    )


def _soql_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def query_soql(
    instance_url: str,
    access_token: str,
    soql: str,
    *,
    api_version: str = DEFAULT_API_VERSION,
) -> dict[str, Any]:
    return _request(
        "GET",
        instance_url,
        access_token,
        "/query",
        params={"q": soql},
        api_version=api_version,
    )


def query_soql_all(
    instance_url: str, access_token: str, soql: str, *, max_records: int,
    api_version: str = DEFAULT_API_VERSION,
) -> dict[str, Any]:
    """Follow only provider-relative query cursors; never claim partial results are complete."""
    if type(max_records) is not int or not 1 <= max_records <= 10000:
        raise SalesforceAPIError("Invalid bounded query record limit")
    page = query_soql(instance_url, access_token, soql, api_version=api_version)
    records: list[Any] = []
    seen: set[str] = set()
    total = None
    pages = 0
    prefix = f"/services/data/{api_version}"
    while True:
        pages += 1
        if (not isinstance(page, dict) or type(page.get("done")) is not bool
                or not isinstance(page.get("records"), list)
                or type(page.get("totalSize")) is not int or page["totalSize"] < 0
                or (total is not None and total != page["totalSize"])):
            raise SalesforceAPIError("Malformed or inconsistent Salesforce query page")
        total = page["totalSize"]
        batch = page["records"]
        observed_count = len(records) + len(batch)
        if observed_count > total or (page["done"] and observed_count != total):
            raise SalesforceAPIError("Salesforce query census count mismatch")
        records.extend(batch[:max_records - len(records)])
        complete = page["done"] and observed_count <= max_records
        if complete or observed_count >= max_records or pages >= 100:
            return {"results": records, "pages": pages, "truncated": not complete,
                    "coverage": {"complete": complete, "max_records": max_records,
                                 "total_reported": total, "returned": len(records)}}
        cursor = page.get("nextRecordsUrl")
        if (not batch or not isinstance(cursor, str)
                or not re.fullmatch(re.escape(prefix) + r"/query/[A-Za-z0-9_-]+", cursor)
                or cursor in seen):
            raise SalesforceAPIError("Invalid or repeated Salesforce query cursor")
        seen.add(cursor)
        page = _request("GET", instance_url, access_token, cursor[len(prefix):], api_version=api_version)


def read_open_opportunities(instance_url: str, access_token: str, *, max_records: int) -> dict[str, Any]:
    """Read existing opportunities only. Global stages do not prove create/transition eligibility."""
    from app.connectors.open_pipeline_evidence import filter_confirmed_open_records

    opportunities = query_soql_all(
        instance_url, access_token,
        "SELECT Id, Name, StageName, IsClosed, Amount, CloseDate, CreatedDate, LastActivityDate, NextStep "
        "FROM Opportunity WHERE IsClosed = false ORDER BY Id",
        max_records=max_records,
    )
    catalog = query_soql_all(
        instance_url, access_token,
        "SELECT ApiName, IsClosed, IsActive FROM OpportunityStage ORDER BY Id",
        max_records=2000,
    )
    states: dict[tuple[str, str], list[bool | None]] = {}
    if catalog["coverage"]["complete"]:
        for row in catalog["results"]:
            if not isinstance(row, dict) or not isinstance(row.get("ApiName"), str) or not row["ApiName"]:
                # An unknown stage identity could duplicate any named stage.
                states.clear()
                break
            closed = row.get("IsClosed")
            states.setdefault(("opportunity", row["ApiName"]), []).append(
                closed if type(closed) is bool and row.get("IsActive") is True else None)
    def stage(row: dict[str, Any]) -> tuple[str, str] | None:
        name = row.get("StageName")
        return ("opportunity", name) if isinstance(name, str) and name else None

    def is_open(row: dict[str, Any]) -> bool:
        return row.get("IsClosed") is False and valid_opportunity_id(row.get("Id"))

    if not catalog["coverage"]["complete"]:
        opportunities = {**opportunities, "truncated": True}
    result = filter_confirmed_open_records(
        opportunities, states, record_id=lambda row: canonical_salesforce_id(row.get("Id"), "006"),
        record_stage=stage, record_open=is_open, require_complete=True,
    )
    result["update_contract"] = {"allowed_properties": ["NextStep"], "stage_transition_qualified": False}
    return result


def canonical_salesforce_id(value: Any, prefix: str) -> str | None:
    """Return the case-preserving 18-character Salesforce ID for a typed object.

    Validate the check suffix rather than allowing two 15-character IDs that
    differ only in case to collide in the shared outcome ledger.
    """
    if not isinstance(value, str) or not re.fullmatch(re.escape(prefix) + r"[A-Za-z0-9]{12}(?:[A-Z0-5]{3})?", value):
        return None
    base = value[:15]
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ012345"
    suffix = "".join(alphabet[sum(1 << i for i, char in enumerate(base[n:n+5]) if char.isupper())]
                     for n in range(0, 15, 5))
    canonical = base + suffix
    return canonical if len(value) == 15 or value == canonical else None


def valid_opportunity_id(value: Any) -> bool:
    """The provider census and shared update use exact canonical record IDs."""
    return isinstance(value, str) and len(value) == 18 and canonical_salesforce_id(value, "006") == value


def create_lead(
    instance_url: str,
    access_token: str,
    fields: dict[str, Any],
    *,
    api_version: str = DEFAULT_API_VERSION,
) -> dict[str, Any]:
    return _request(
        "POST",
        instance_url,
        access_token,
        "/sobjects/Lead",
        json_body=fields,
        api_version=api_version,
    )


def search_leads(
    instance_url: str,
    access_token: str,
    *,
    soql: str | None = None,
    email: str | None = None,
    company: str | None = None,
    status: str | None = None,
    limit: int = 25,
    api_version: str = DEFAULT_API_VERSION,
) -> dict[str, Any]:
    if soql:
        query = soql.strip()
    else:
        clauses: list[str] = []
        if email:
            clauses.append(f"Email = '{_soql_escape(str(email))}'")
        if company:
            clauses.append(f"Company = '{_soql_escape(str(company))}'")
        if status:
            clauses.append(f"Status = '{_soql_escape(str(status))}'")
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        lim = max(1, min(int(limit), 200))
        query = f"SELECT Id, FirstName, LastName, Email, Company, Status FROM Lead{where} LIMIT {lim}"
    return query_soql(instance_url, access_token, query, api_version=api_version)


def search_contacts(
    instance_url: str,
    access_token: str,
    *,
    soql: str | None = None,
    email: str | None = None,
    name: str | None = None,
    limit: int = 25,
    api_version: str = DEFAULT_API_VERSION,
) -> dict[str, Any]:
    """Search Salesforce Contact objects (not Lead)."""
    if soql:
        query = soql.strip()
    else:
        clauses: list[str] = []
        if email:
            clauses.append(f"Email = '{_soql_escape(str(email))}'")
        if name:
            safe = _soql_escape(str(name))
            clauses.append(
                f"(Name LIKE '%{safe}%' OR FirstName LIKE '%{safe}%' OR LastName LIKE '%{safe}%')"
            )
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        lim = max(1, min(int(limit), 200))
        query = (
            "SELECT Id, FirstName, LastName, Name, Email, AccountId "
            f"FROM Contact{where} LIMIT {lim}"
        )
    return query_soql(instance_url, access_token, query, api_version=api_version)


def get_opportunity(
    instance_url: str,
    access_token: str,
    opportunity_id: str,
    *,
    fields: list[str] | None = None,
    api_version: str = DEFAULT_API_VERSION,
) -> dict[str, Any]:
    params = {}
    if fields:
        params["fields"] = ",".join(fields)
    return _request(
        "GET",
        instance_url,
        access_token,
        f"/sobjects/Opportunity/{opportunity_id}",
        params=params or None,
        api_version=api_version,
    )


def update_opportunity(
    instance_url: str,
    access_token: str,
    opportunity_id: str,
    fields: dict[str, Any],
    *,
    api_version: str = DEFAULT_API_VERSION,
) -> dict[str, Any]:
    # As for create_opportunity, avoid a second provider effect after an
    # ambiguous 5xx/transport failure. Read-only calls retain bounded retries.
    return _request(
        "PATCH",
        instance_url,
        access_token,
        f"/sobjects/Opportunity/{opportunity_id}",
        json_body=fields,
        api_version=api_version,
        retries=0,
    )


def create_account(
    instance_url: str,
    access_token: str,
    fields: dict[str, Any],
    *,
    api_version: str = DEFAULT_API_VERSION,
) -> dict[str, Any]:
    return _request(
        "POST",
        instance_url,
        access_token,
        "/sobjects/Account",
        json_body=fields,
        api_version=api_version,
    )


def update_account(
    instance_url: str,
    access_token: str,
    account_id: str,
    fields: dict[str, Any],
    *,
    api_version: str = DEFAULT_API_VERSION,
) -> dict[str, Any]:
    return _request(
        "PATCH",
        instance_url,
        access_token,
        f"/sobjects/Account/{account_id}",
        json_body=fields,
        api_version=api_version,
    )


def create_task(
    instance_url: str,
    access_token: str,
    fields: dict[str, Any],
    *,
    api_version: str = DEFAULT_API_VERSION,
) -> dict[str, Any]:
    return _request(
        "POST",
        instance_url,
        access_token,
        "/sobjects/Task",
        json_body=fields,
        api_version=api_version,
    )
