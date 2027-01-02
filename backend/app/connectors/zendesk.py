"""Zendesk Support API client (STA-21)."""
from __future__ import annotations

import base64
from typing import Any

import httpx

TIMEOUT_SEC = 30.0


class ZendeskAPIError(Exception):
    def __init__(self, message: str, *, status_code: int | None = None, details: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.details = details


def _auth_header(email: str, api_token: str) -> str:
    raw = f"{email}/token:{api_token}"
    return "Basic " + base64.b64encode(raw.encode()).decode()


def _authorization_header(
    *,
    email: str | None,
    api_token: str | None,
    oauth_access_token: str | None,
) -> str:
    if oauth_access_token:
        return f"Bearer {oauth_access_token}"
    if email and api_token:
        return _auth_header(email, api_token)
    raise ZendeskAPIError("Zendesk credentials missing (OAuth token or email/api_token)")


def _request(
    subdomain: str,
    email: str | None,
    api_token: str | None,
    method: str,
    path: str,
    *,
    oauth_access_token: str | None = None,
    json_body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    url = f"https://{subdomain}.zendesk.com/api/v2{path}"
    headers = {
        "Authorization": _authorization_header(
            email=email,
            api_token=api_token,
            oauth_access_token=oauth_access_token,
        ),
        "Content-Type": "application/json",
    }
    with httpx.Client(timeout=TIMEOUT_SEC) as client:
        response = client.request(method, url, headers=headers, json=json_body, params=params)
    if response.status_code >= 400:
        detail: Any = None
        try:
            detail = response.json()
        except Exception:
            detail = response.text[:500]
        raise ZendeskAPIError(
            f"Zendesk API {response.status_code}: {path}",
            status_code=response.status_code,
            details=detail,
        )
    if not response.text:
        return {}
    return response.json()


def get_ticket(
    subdomain: str,
    email: str | None,
    api_token: str | None,
    ticket_id: int | str,
    *,
    oauth_access_token: str | None = None,
) -> dict[str, Any]:
    data = _request(
        subdomain,
        email,
        api_token,
        "GET",
        f"/tickets/{ticket_id}.json",
        oauth_access_token=oauth_access_token,
    )
    return data.get("ticket") or data


def create_ticket(
    subdomain: str,
    email: str | None,
    api_token: str | None,
    *,
    subject: str,
    comment: str,
    requester_email: str | None = None,
    priority: str | None = None,
    tags: list[str] | None = None,
    oauth_access_token: str | None = None,
) -> dict[str, Any]:
    ticket: dict[str, Any] = {
        "subject": subject,
        "comment": {"body": comment},
    }
    if requester_email:
        ticket["requester"] = {"email": requester_email}
    if priority:
        ticket["priority"] = priority
    if tags:
        ticket["tags"] = tags
    data = _request(
        subdomain,
        email,
        api_token,
        "POST",
        "/tickets.json",
        oauth_access_token=oauth_access_token,
        json_body={"ticket": ticket},
    )
    return data.get("ticket") or data


def update_ticket(
    subdomain: str,
    email: str | None,
    api_token: str | None,
    ticket_id: int | str,
    *,
    status: str | None = None,
    priority: str | None = None,
    comment: str | None = None,
    tags: list[str] | None = None,
    oauth_access_token: str | None = None,
) -> dict[str, Any]:
    ticket: dict[str, Any] = {}
    if status:
        ticket["status"] = status
    if priority:
        ticket["priority"] = priority
    if tags is not None:
        ticket["tags"] = tags
    if comment:
        ticket["comment"] = {"body": comment, "public": True}
    data = _request(
        subdomain,
        email,
        api_token,
        "PUT",
        f"/tickets/{ticket_id}.json",
        oauth_access_token=oauth_access_token,
        json_body={"ticket": ticket},
    )
    return data.get("ticket") or data


def search_tickets(
    subdomain: str,
    email: str | None,
    api_token: str | None,
    *,
    query: str,
    limit: int = 100,
    oauth_access_token: str | None = None,
) -> list[dict[str, Any]]:
    """Zendesk search API — e.g. type:ticket status:solved updated>YYYY-MM-DD."""
    if not query.strip():
        raise ZendeskAPIError("search query is required")
    per_page = min(max(int(limit), 1), 100)
    data = _request(
        subdomain,
        email,
        api_token,
        "GET",
        "/search.json",
        oauth_access_token=oauth_access_token,
        params={"query": query, "per_page": per_page},
    )
    tickets: list[dict[str, Any]] = []
    for item in data.get("results") or []:
        if not isinstance(item, dict):
            continue
        ticket = item.get("ticket") if item.get("result_type") == "ticket" else item
        if isinstance(ticket, dict):
            tickets.append(dict(ticket))
    return tickets


def list_resolved_tickets_since(
    subdomain: str,
    email: str | None,
    api_token: str | None,
    *,
    since_date: str,
    limit: int = 100,
    oauth_access_token: str | None = None,
) -> list[dict[str, Any]]:
    """Resolved/solved tickets updated on or after since_date (YYYY-MM-DD)."""
    q = f"type:ticket status:solved updated>={since_date}"
    return search_tickets(
        subdomain,
        email,
        api_token,
        query=q,
        limit=limit,
        oauth_access_token=oauth_access_token,
    )


def add_ticket_tags(
    subdomain: str,
    email: str | None,
    api_token: str | None,
    ticket_id: int | str,
    tags: list[str],
    *,
    oauth_access_token: str | None = None,
) -> dict[str, Any]:
    data = _request(
        subdomain,
        email,
        api_token,
        "PUT",
        f"/tickets/{ticket_id}/tags.json",
        oauth_access_token=oauth_access_token,
        json_body={"tags": tags},
    )
    return data.get("tags") or data


def close_ticket(
    subdomain: str,
    email: str | None,
    api_token: str | None,
    ticket_id: int | str,
    *,
    comment: str | None = None,
    oauth_access_token: str | None = None,
) -> dict[str, Any]:
    return update_ticket(
        subdomain,
        email,
        api_token,
        ticket_id,
        status="closed",
        comment=comment or "Compensated by Gravitre (workflow rollback)",
        oauth_access_token=oauth_access_token,
    )


def list_tickets(
    subdomain: str,
    email: str | None,
    api_token: str | None,
    *,
    status: str | None = None,
    limit: int = 25,
    page: int = 1,
    newest_first: bool = False,
    with_requester: bool = False,
    oauth_access_token: str | None = None,
) -> list[dict[str, Any]]:
    per_page = min(max(int(limit), 1), 100)
    params: dict[str, Any] = {"per_page": per_page}
    if page > 1:
        params["page"] = page
    if newest_first:  # Zendesk lists the oldest first.
        params |= {"sort_by": "created_at", "sort_order": "desc"}
    if with_requester:
        params["include"] = "users"
    if status:
        params["status"] = status
    data = _request(
        subdomain,
        email,
        api_token,
        "GET",
        "/tickets.json",
        oauth_access_token=oauth_access_token,
        params=params,
    )
    tickets = data.get("tickets")
    if not isinstance(tickets, list):  # Not the same as having no tickets.
        raise ZendeskAPIError("Zendesk didn't answer with a list of tickets")
    emails = {u.get("id"): u.get("email") for u in data.get("users") or [] if isinstance(u, dict)} if with_requester else {}
    return [{**t, **({"requester_email": emails.get(t.get("requester_id"))} if with_requester else {})} for t in tickets if isinstance(t, dict)]


def get_user(
    subdomain: str,
    email: str | None,
    api_token: str | None,
    user_id: int | str,
    *,
    oauth_access_token: str | None = None,
) -> dict[str, Any]:
    data = _request(
        subdomain,
        email,
        api_token,
        "GET",
        f"/users/{user_id}.json",
        oauth_access_token=oauth_access_token,
    )
    return data.get("user") or data


def merge_tickets(
    subdomain: str,
    email: str | None,
    api_token: str | None,
    target_ticket_id: int | str,
    *,
    source_ticket_ids: list[int | str],
    oauth_access_token: str | None = None,
) -> dict[str, Any]:
    if not source_ticket_ids:
        raise ZendeskAPIError("source_ticket_ids is required")
    return _request(
        subdomain,
        email,
        api_token,
        "POST",
        f"/tickets/{target_ticket_id}/merge.json",
        oauth_access_token=oauth_access_token,
        json_body={"ids": [int(t) for t in source_ticket_ids]},
    )


def apply_macro(
    subdomain: str,
    email: str | None,
    api_token: str | None,
    ticket_id: int | str,
    macro_id: int | str,
    *,
    oauth_access_token: str | None = None,
) -> dict[str, Any]:
    return _request(
        subdomain,
        email,
        api_token,
        "PUT",
        f"/tickets/{ticket_id}/macros/{macro_id}/apply.json",
        oauth_access_token=oauth_access_token,
    )


def create_side_conversation(
    subdomain: str,
    email: str | None,
    api_token: str | None,
    ticket_id: int | str,
    *,
    subject: str,
    body: str,
    to_emails: list[str] | None = None,
    oauth_access_token: str | None = None,
) -> dict[str, Any]:
    message: dict[str, Any] = {"subject": subject, "body": body}
    if to_emails:
        message["to"] = [{"email": e} for e in to_emails]
    return _request(
        subdomain,
        email,
        api_token,
        "POST",
        f"/tickets/{ticket_id}/side_conversations.json",
        oauth_access_token=oauth_access_token,
        json_body={"message": message},
    )
