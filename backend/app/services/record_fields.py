"""The fields a connected app really has on a record, its custom ones included.

Read from the app each time. Used to offer fields in the workflow builder, and to refuse a change that names a field
the app doesn't have, or won't let Gravitre set, before anything is sent.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

from app.core.logging import get_logger
from app.services.tool_types import ToolContext, ToolError, ToolRateLimitedError, ToolValidationError

logger = get_logger(__name__)


@dataclass(frozen=True)
class RecordType:
    vendor: str
    name: str  # as the app calls it
    holder: str  # the action's argument that carries the fields


_CONTACTS, _DEALS, _TICKETS = (RecordType("hubspot", name, "properties") for name in ("contacts", "deals", "tickets"))
_LEAD, _ACCOUNT, _OPPORTUNITY = (RecordType("salesforce", name, "fields") for name in ("Lead", "Account", "Opportunity"))

RECORD_TYPES: dict[str, RecordType] = {
    "hubspot.contacts.create": _CONTACTS, "hubspot.contacts.update": _CONTACTS,
    "hubspot.deals.create": _DEALS, "hubspot.deals.update": _DEALS,
    "hubspot.tickets.create": _TICKETS,
    "salesforce.leads.create": _LEAD, "salesforce.leads.update": _LEAD,
    "salesforce.accounts.create": _ACCOUNT, "salesforce.accounts.update": _ACCOUNT,
    "salesforce.opportunities.create": _OPPORTUNITY, "salesforce.opportunities.update": _OPPORTUNITY,
}

# Every account has these and they can be set, so a change that names only these needs no extra read.
_ALWAYS_THERE: dict[RecordType, frozenset[str]] = {
    _CONTACTS: frozenset({"email", "firstname", "lastname", "company", "phone", "jobtitle", "website", "lifecyclestage", "hs_lead_status"}),
    _DEALS: frozenset({"dealname", "dealstage", "amount", "closedate", "pipeline", "hs_next_step", "description", "hubspot_owner_id"}),
    _TICKETS: frozenset({"subject", "content", "hs_pipeline", "hs_pipeline_stage", "hs_ticket_priority", "hubspot_owner_id"}),
    _LEAD: frozenset({"FirstName", "LastName", "Company", "Email", "Phone", "Title", "Status", "LeadSource", "Description"}),
    _ACCOUNT: frozenset({"Name", "Phone", "Website", "Industry", "Description", "Type"}),
    _OPPORTUNITY: frozenset({"Name", "StageName", "CloseDate", "Amount", "NextStep", "Description", "AccountId", "Type", "LeadSource"}),
}


# Names the fields a change empties. A field that is only left out, or has no value, is never emptied.
CLEARING = "clear_fields"


def cleared(params: dict[str, Any] | None) -> list[str]:
    """The fields this change empties, as the approver saw them."""
    names = (params or {}).get(CLEARING)
    return [name for name in names if isinstance(name, str) and name.strip()] if isinstance(names, list) else []


def values_to_send(action: str, params: dict[str, Any], values: Any) -> Any:
    """The record's fields as the app takes them, the ones to empty included. HubSpot empties a field with empty text, Salesforce with null."""
    names = cleared(params)
    if not names:
        return values
    return {**(values if isinstance(values, dict) else {}), **dict.fromkeys(names, "" if action.startswith("hubspot.") else None)}


def _choices(rows: Any, on: Any) -> list[dict[str, str]]:
    return [{"value": str(row["value"]), "label": str(row.get("label") or row["value"])}
            for row in rows or [] if isinstance(row, dict) and row.get("value") not in (None, "") and on(row)]


def _hubspot_field(row: dict[str, Any]) -> dict[str, Any]:
    limits = row.get("modificationMetadata") if isinstance(row.get("modificationMetadata"), dict) else {}
    return {
        "name": str(row["name"]), "label": str(row.get("label") or row["name"]), "type": str(row.get("type") or "string"),
        "custom": row.get("hubspotDefined") is not True,
        "can_set": not (limits.get("readOnlyValue") or row.get("calculated")),
        "several": row.get("fieldType") == "checkbox",
        "choices": _choices(row.get("options"), lambda option: not option.get("hidden")),
        "accepts": [choice["value"] for choice in _choices(row.get("options"), lambda _option: True)],  # Hidden ones still work.
        "fixed_choices": row.get("type") in ("enumeration", "bool") and bool(row.get("options")) and not row.get("externalOptions"),
    }


def _salesforce_field(row: dict[str, Any], *, creating: bool) -> dict[str, Any]:
    return {
        "name": str(row["name"]), "label": str(row.get("label") or row["name"]), "type": str(row.get("type") or "string"),
        "custom": row.get("custom") is True,
        "can_set": row.get("createable" if creating else "updateable") is True and not row.get("calculated"),
        "several": row.get("type") == "multipicklist",
        "choices": (choices := _choices(row.get("picklistValues"), lambda option: option.get("active") is not False)),
        "accepts": [choice["value"] for choice in choices],
        "fixed_choices": row.get("type") in ("picklist", "multipicklist") and row.get("restrictedPicklist") is True,
    }


def _read(kind: RecordType, action: str, *session: str) -> list[dict[str, Any]]:
    if kind.vendor == "hubspot":
        from app.connectors.hubspot import list_properties

        rows = [_hubspot_field(row) for row in list_properties(*session, kind.name) if row.get("name")]
    else:
        from app.connectors.salesforce import describe_fields

        rows = [_salesforce_field(row, creating=action.endswith(".create"))
                for row in describe_fields(*session, kind.name) if row.get("name")]
    return sorted(rows, key=lambda field: (not field["custom"], field["label"].lower(), field["name"]))


def _session(kind: RecordType, ctx: ToolContext, params: dict[str, Any], **admission: Any) -> tuple[str, ...]:
    """The connection's ID, then what its reads take."""
    from app.services import tool_service

    if kind.vendor == "hubspot":
        return tool_service._hubspot_connector_and_token(ctx, params, **admission)
    connector_id, token, instance_url = tool_service._salesforce_connector_and_session(ctx, params, **admission)
    return connector_id, instance_url, token


def fields_for_action(ctx: ToolContext, action: str, connector_id: str | None = None) -> dict[str, Any] | None:
    """What the builder can offer for this action, or None when the action doesn't set a record's fields."""
    import httpx

    from app.connectors.hubspot import HubSpotAPIError
    from app.connectors.rate_limit import RateLimitError
    from app.connectors.salesforce import SalesforceAPIError
    from app.services.tool_service import _handle_hubspot_error, _handle_salesforce_error

    kind = RECORD_TYPES.get(action)
    if kind is None:
        return None
    try:
        found_id, *session = _session(kind, ctx, {"connector_id": connector_id} if connector_id else {})
        fields = _read(kind, action, *session)
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    except SalesforceAPIError as exc:
        raise _handle_salesforce_error(exc) from exc
    except RateLimitError as exc:
        raise ToolRateLimitedError("Too many requests to this app just now") from exc
    except httpx.HTTPError as exc:
        raise ToolError("The app couldn't be reached", code="app_not_reached") from exc
    return {"action": action, "connector_id": found_id, "holder": kind.holder,
            "fields": [{k: v for k, v in field.items() if k not in ("can_set", "accepts")} for field in fields if field["can_set"]]}


def _moment(value: Any, *, epoch: bool) -> datetime | None:
    """A date or time as one instant. A plain date is its midnight in UTC, which is how HubSpot keeps one."""
    text = str(value).strip()
    try:
        if epoch and text.lstrip("-").isdigit():
            return datetime.fromtimestamp(int(text) / 1000, tz=timezone.utc)
        if len(text) == 10:
            day = date.fromisoformat(text)
            return datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
        found = datetime.fromisoformat(text)
    except (ValueError, OverflowError, OSError):
        return None
    return found if found.tzinfo else None  # Without a zone, which instant it is isn't known.


def same_value(ctx: ToolContext, action: str, name: str, sent: Any, held: Any, read: dict[str, Any] | None = None) -> bool:
    """Whether the app holds the value that was sent, written another way: choices in another order, a time in another
    zone or form, or a Salesforce ID's long form. What counts depends on the field, so its kind is read from the app;
    when that can't be read, the two aren't called the same. ``read`` keeps the list between calls for one record."""
    kind = RECORD_TYPES.get(action)
    if kind is None:
        return False
    try:
        read = {} if read is None else read
        if "fields" not in read:
            read["fields"] = []  # Not asked again for this record if it fails.
            connection = {"connector_id": ctx.connector_id} if getattr(ctx, "connector_id", None) else {}
            read["fields"] = _read(kind, action, *_session(kind, ctx, connection, admit_read=lambda _id: True)[1:])
        fields = read["fields"]
    except Exception as exc:  # noqa: BLE001
        logger.warning("record_fields_not_read action=%s error=%s", action, type(exc).__name__)
        return False
    salesforce = kind.vendor == "salesforce"
    field = next((f for f in fields if (f["name"].lower() == name.lower() if salesforce else f["name"] == name)), None)
    if field is None:
        return False
    if field["several"]:
        one, other = ({part.strip() for part in str(value).split(";") if part.strip()} for value in (sent, held))
        return bool(one) and one == other
    if field["type"] in ("date", "datetime"):
        at = _moment(sent, epoch=not salesforce)
        return at is not None and at == _moment(held, epoch=not salesforce)
    if salesforce and field["type"] in ("reference", "id"):
        one, other = str(sent), str(held)
        return {len(one), len(other)} == {15, 18} and one[:15] == other[:15]
    return False


def _refused(why: str) -> ToolValidationError:
    from app.services.run_stop_reason import FIELD_REFUSED

    return ToolValidationError(why, code=FIELD_REFUSED)


def refuse_fields_the_app_does_not_have(ctx: ToolContext, action: str, params: dict[str, Any]) -> None:
    """Stop a change before it's sent when the app has no such field, won't let it be set, or has no such choice.

    Called before a run's write is committed to being sent: after that, a refusal can't be told from a change that got through.
    The list is read on the token the change itself takes, so the change isn't kept waiting for a second one.
    When the app can't say which fields it has, the change goes on as before: the app refuses an unknown field itself.
    """
    kind = RECORD_TYPES.get(action)
    if kind is None:
        if CLEARING in params:
            raise _refused("This action can't empty fields. Nothing was changed.")
        return
    values = params.get(kind.holder) or params.get("properties") or {}
    emptied = cleared(params)
    same = str.lower if kind.vendor == "salesforce" else str  # HubSpot names are lower case. Salesforce takes any case.
    if CLEARING in params and (not action.endswith(".update") or not emptied or len(emptied) != len(params[CLEARING])):
        raise _refused("The fields to empty must be a list of names, on a change to a record that exists. Nothing was changed.")
    if not isinstance(values, dict):
        return
    if both := {same(name) for name in values} & {same(name) for name in emptied}:
        raise _refused(f"{min(both)} has a value and is also to be emptied. Nothing was changed.")
    if action.endswith(".update") and (blank := [name for name, value in values.items() if value is None]):
        raise _refused(f"{blank[0]} has no value. To empty a field, choose that for it. Nothing was changed.")
    if {*values, *emptied} <= _ALWAYS_THERE[kind]:
        return
    try:
        known = {field["name"]: field for field in _read(kind, action, *_session(kind, ctx, params, admit_read=lambda _id: True)[1:])}
    except Exception as exc:  # noqa: BLE001
        logger.warning("record_fields_not_read action=%s error=%s", action, type(exc).__name__)
        return
    if not known:
        return
    by_name = {same(name): field for name, field in known.items()}
    for name, value in {**values, **dict.fromkeys(emptied)}.items():
        field = by_name.get(same(name))
        if field is None:
            raise _refused(f"{kind.vendor} has no field called {name}. Nothing was changed.")
        if not field["can_set"]:
            raise _refused(f"{kind.vendor} doesn't let {name} be changed. Nothing was changed.")
        if field["fixed_choices"] and value not in (None, ""):
            allowed = set(field["accepts"])
            text = ("true" if value else "false") if isinstance(value, bool) else str(value)
            chosen = [part for part in text.split(";") if part] if field["several"] else [text]
            if any(part not in allowed for part in chosen):
                raise _refused(f"{kind.vendor} has no such choice for {name}. Nothing was changed.")
