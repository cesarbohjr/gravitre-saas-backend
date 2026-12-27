"""Internal provenance for measuring a separately approved governed write (Freshservice v1 and A9 for v2)."""
from __future__ import annotations

import re
from typing import Any

RECEIPT_SOURCE_ARG = "_approved_measurement_source"
# On that source: what the record held just before the write, for whoever checks an unconfirmed one.
# It proves nothing about who changed the record, and is never part of the source's identity.
OBSERVED_BEFORE = "observed_before"
READ_EXPECTED_SOURCE = "_expected_measurement_source"


# Nango's published Freshservice provider: the account is the connection's
# ``connection_config.subdomain`` (proxy base ``https://{subdomain}.freshservice.com``).
_FRESHSERVICE_SUBDOMAIN = re.compile(r"[a-z0-9_-]+")
FRESHSERVICE_STATUS_WRITE = "freshservice.tickets.update_status"


def freshservice_account(value: Any) -> str | None:
    """A well-formed Freshservice account subdomain, or None."""
    return value if isinstance(value, str) and _FRESHSERVICE_SUBDOMAIN.fullmatch(value) else None


def freshservice_provider_id(value: Any) -> int | None:
    """Provider ids are positive integers. Booleans and blanks never match."""
    if type(value) is int and value > 0:
        return value
    if isinstance(value, str) and value.isascii() and value.isdigit() and int(value) > 0:
        return int(value)
    return None


def measurement_source(value: Any) -> dict[str, str] | None:
    """Copy only the four typed source identifiers; missing proof never matches."""
    if not isinstance(value, dict):
        return None
    connector, environment, account, record = (value.get(k) for k in
                                               ("connector_id", "environment", "account", "record_id"))
    if (not isinstance(connector, str) or not connector or connector != connector.strip()
            or not isinstance(environment, str) or not environment or environment != environment.strip()):
        return None
    vendor = value.get("source_system")
    if vendor == "salesforce":
        from app.connectors.salesforce import canonical_salesforce_id, valid_opportunity_id

        if (not isinstance(account, str) or len(account) != 18
                or canonical_salesforce_id(account, "00D") != account or not valid_opportunity_id(record)):
            return None
        return {"connector_id": connector, "environment": environment, "account": account,
                "record_id": record, "source_system": vendor}
    if (vendor is not None or not isinstance(account, str) or re.fullmatch(r"[a-z0-9_-]+", account) is None
            or type(record) not in (int, str) or re.fullmatch(r"[1-9][0-9]{0,18}", str(record)) is None):
        return None
    return {"connector_id": connector, "environment": environment, "account": account, "record_id": str(record)}



# ---- A9 for connector-neutral governed writes (Core contract, #638 7683610046) -------------------------------
# One helper per field, shared by the write side (tool_service binds the approved source on the fenced receipt)
# and the read side (play_outcome_measurement builds the observed source from the read that ran). Any missing
# field means no source: the write still runs and earns no credit. Freshservice v1 keeps its own path.

_ACCOUNT = re.compile(r"[a-z0-9_-]+")


def connector_account(connector: Any, *, client: Any = None, org_id: str = "") -> str | None:
    """The provider account from the connector's own verified record, never from a run, step or arguments.

    Built-in providers preserve their existing identity contracts. Public SDK
    connectors may register a trusted account resolver; absent verified provenance,
    other systems earn no Objective credit rather than a guessed one.
    """
    if not isinstance(connector, dict):
        return None
    vendor = str(connector.get("type") or "").strip().lower()
    config = connector.get("config") if isinstance(connector.get("config"), dict) else {}
    account: Any = None
    if vendor == "hubspot":
        from app.services.hubspot_urls import extract_hub_id

        account = extract_hub_id(config)
    elif vendor == "salesforce":
        from app.connectors.salesforce import canonical_salesforce_id

        return canonical_salesforce_id(config.get("salesforce_org_id"), "00D")
    elif client is not None and org_id:
        from app.connectors.sdk.registry import public_partner_measurement_identity

        # The same scoped resolver is used on the approved write and observed
        # read. No generic config-key, model argument or connector-id fallback.
        return public_partner_measurement_identity(client, org_id, connector)
    text = str(account).strip().lower() if account is not None else ""
    return text if _ACCOUNT.fullmatch(text) else None


def record_id_fields(action: Any) -> tuple[str, ...] | None:
    """The record-id argument names the write's paired verification recipe declares, or None.

    The recipe whose ``match_actions`` include the write, for the write's own system, is the contract that
    pairs the write with its re-read (``objective_write_contract`` uses the same rule). Several recipes must
    agree; only plain (undotted) names are arguments.
    """
    from app.outcome_packs.registry import verification_recipes

    if not isinstance(action, str) or "." not in action:
        return None
    vendor = action.split(".", 1)[0]
    shapes = {(r.read_action, r.record_id_param, tuple(r.record_id_fields))
              for _pack, r in verification_recipes() if action in r.match_actions and r.source_system == vendor}
    if len(shapes) != 1:
        return None
    fields = tuple(f for f in next(iter(shapes))[2] if "." not in f)
    return fields or None


def _first_record(fields: tuple[str, ...] | None, values: Any) -> Any:
    if not fields or not isinstance(values, dict):
        return None
    return next((values[f] for f in fields if values.get(f) not in (None, "")), None)


def sealed_record_id(action: Any, arguments: Any) -> str | None:
    """The record id the write's arguments name, by its recipe's record-id fields (None when unnamed)."""
    record = _first_record(record_id_fields(action), arguments)
    return str(record) if record is not None else None


def approved_write_source(client: Any, org_id: str, *, environment: str, connector_id: str, action: str,
                          arguments: Any) -> dict[str, str] | None:
    """The approved measurement source for one governed write, or None (bind nothing; the write still runs)."""
    from app.connectors.repository import get_connector

    if not connector_id or not environment:
        return None
    connector = get_connector(client, org_id, connector_id, environment_name=environment)
    if not isinstance(connector, dict) or str(connector.get("id")) != connector_id:
        return None
    vendor = str(connector.get("type") or connector.get("vendor") or "").lower()
    if not isinstance(action, str) or not vendor or action.partition(".")[0] != vendor:
        return None
    from app.connectors.sdk.registry import get_public_partner_action

    sdk_action = get_public_partner_action(action)
    if sdk_action is not None:
        if str(connector.get("environment") or "") != environment:
            return None
        # SDK field-assert proof only binds existing records. Other actions
        # can execute under policy but cannot earn governed Objective credit.
        from app.connectors.sdk.registry import get_public_partner_verification
        proof = get_public_partner_verification(action)
        if (sdk_action.kind != "write" or proof is None
                or record_id_fields(action) != (proof.record_id_param,)):
            return None
        # Keep the existing normalized record shape and numeric-id receipt
        # format. The SDK effect-verification declaration and business recipe
        # must agree on the same record, not independently infer an identity.
        from app.outcome_packs.registry import verification_recipes
        recipes = [r for _, r in verification_recipes()
                   if action in r.match_actions and r.source_system == vendor]
        if not recipes or any(
            r.read_action != f"{vendor}.{proof.read_action}"
            or r.record_id_param != proof.read_id_param
            or r.record_type != proof.record_path or proof.record_id_field != "id"
            for r in recipes
        ):
            return None
    if vendor == "salesforce":
        # Only existing Opportunity updates are qualified here. The existing
        # SQL create-readback contract is numeric and is not silently widened.
        if action not in ("salesforce.opportunities.update", "salesforce.opportunities.update_stage"):
            return None
        ids = [arguments[key] for key in ("opportunity_id", "opportunityId", "deal_id") if key in arguments]
        if not ids or any(value != ids[0] for value in ids):
            return None
    account = (connector_account(connector, client=client, org_id=org_id)
               if sdk_action is not None else connector_account(connector))
    return measurement_source({"connector_id": connector_id, "environment": environment,
                               "account": account,
                               "record_id": _first_record(record_id_fields(action), arguments),
                               **({"source_system": vendor} if vendor == "salesforce" else {})})


def read_response_record_id(record_type: Any, data: Any) -> Any:
    """The id of the record object a recipe read returned, or None.

    The read executor returns the record under the recipe's ``record_type`` (``hubspot.deals.get`` returns
    ``{"deal": {"id": ..., ...}, "evidence": ...}``); its ``id`` is the provider's own record id. Nothing else
    is consulted: never the requested id, never a top-level field."""
    record = data.get(record_type) if isinstance(data, dict) and isinstance(record_type, str) and record_type else None
    return record.get("id") if isinstance(record, dict) else None


def observed_read_source(client: Any, org_id: str, *, connector_id: Any, record_type: Any,
                         data: Any) -> dict[str, str] | None:
    """The observed source of a read that ran: its connector, that connector row's environment and account,
    and the record id the provider returned in the read's record object (never the requested id)."""
    from app.connectors.repository import get_connector

    if not isinstance(connector_id, str) or not connector_id:
        return None
    rows = (client.table("connectors").select("id, org_id, type, config, environment")
            .eq("id", connector_id).eq("org_id", org_id).limit(1).execute().data or [])
    connector = rows[0] if rows and isinstance(rows[0], dict) else None
    if connector is None:
        return None
    environment = connector.get("environment")
    # The row must be the connector the platform resolves for its own environment (no cross-environment fallback).
    resolved = get_connector(client, org_id, connector_id, environment_name=str(environment or ""))
    if not isinstance(resolved, dict) or resolved.get("environment") != environment:
        return None
    vendor = str(connector.get("type") or connector.get("vendor") or "").lower()
    record = read_response_record_id(record_type, data)
    if vendor == "salesforce":
        if record_type != "opportunity" or not isinstance(data, dict):
            return None
        opportunity = data.get("opportunity")
        if not isinstance(opportunity, dict):
            return None
        record = opportunity.get("Id")
        if "id" in opportunity and opportunity["id"] != record:
            return None
    if vendor in {"hubspot", "salesforce"}:
        account = connector_account(connector)
    else:
        if (str(resolved.get("id") or "") != connector_id or str(resolved.get("org_id") or "") != org_id
                or str(resolved.get("vendor") or resolved.get("type") or "") != vendor):
            return None
        account = connector_account(resolved, client=client, org_id=org_id)
    return measurement_source({"connector_id": connector_id, "environment": environment,
                               "account": account, "record_id": record,
                               **({"source_system": vendor} if vendor == "salesforce" else {})})


# ---- A9 for creates (Core ruling, #638 7686358689) ------------------------------------------------------------
# A create names no record before dispatch: its fenced receipt binds connector, environment and account only
# (``measurement_source`` of that is None, so the receipt alone earns nothing). The record id is recorded once,
# as receipt provenance (``verified_record_id``), after a verified sealed read-back; the source is composed
# from both only at credit time.

def is_create_write(action: Any, arguments: Any) -> bool:
    """A governed create: its recipe pairs it with a re-read, its verb creates, and its args name no record."""
    if not isinstance(action, str) or not action.rsplit(".", 1)[-1].startswith("create"):
        return False
    return record_id_fields(action) is not None and sealed_record_id(action, arguments) is None


def create_source_fields(value: Any) -> dict[str, str] | None:
    """The three pre-bound fields of a create's source (no record id), or None."""
    if not isinstance(value, dict) or value.get("source_system") is not None or value.get("record_id") not in (None, ""):
        return None
    probe = measurement_source({**{k: value.get(k) for k in ("connector_id", "environment", "account")},
                                "record_id": "1"})
    return {k: probe[k] for k in ("connector_id", "environment", "account")} if probe else None


def approved_create_source(client: Any, org_id: str, *, environment: str, connector_id: str,
                           action: str, arguments: Any) -> dict[str, str] | None:
    """The pre-dispatch half of a create's approved source, or None (bind nothing; the write still runs)."""
    from app.connectors.repository import get_connector

    if not connector_id or not environment or not is_create_write(action, arguments):
        return None
    connector = get_connector(client, org_id, connector_id, environment_name=environment)
    if not isinstance(connector, dict) or str(connector.get("id")) != connector_id:
        return None
    vendor = str(connector.get("type") or connector.get("vendor") or "").lower()
    if not isinstance(action, str) or not vendor or action.partition(".")[0] != vendor:
        return None
    if vendor == "salesforce":
        return None
    return create_source_fields({"connector_id": connector_id, "environment": environment,
                                 "account": connector_account(connector)})
