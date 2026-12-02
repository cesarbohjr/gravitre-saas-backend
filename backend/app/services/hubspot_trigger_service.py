"""Dispatch HubSpot inbound events to workflow runs (STA-16)."""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from app.config import Settings
from app.connectors.hubspot import get_contact, get_deal
from app.connectors.hubspot_oauth import ensure_hubspot_access_token
from app.connectors.hubspot_webhooks import (
    ensure_app_event_subscriptions,
    event_matches_trigger,
    normalize_hubspot_event,
)
from app.services.execution_service import ExecutionService
from app.workflows.repository import get_supabase_client
from app.core.safe_dict import safe_normalize_stored_dict

logger = logging.getLogger(__name__)

# Explicit HubSpot dealstage values only — never invent labels.
_CLOSED_WON_VALUES = frozenset(
    {
        "closedwon",
        "closed_won",
        "closed-won",
        "won",
    }
)
_CLOSED_LOST_VALUES = frozenset(
    {
        "closedlost",
        "closed_lost",
        "closed-lost",
        "lost",
    }
)
CLOSED_WON_DEALSTAGES = _CLOSED_WON_VALUES
CLOSED_LOST_DEALSTAGES = _CLOSED_LOST_VALUES


def map_hubspot_event_to_crm_outcome(event: dict[str, Any], normalized: dict[str, Any]) -> dict[str, Any] | None:
    """Return outcome mapping when evidence is explicit; otherwise None (skip)."""
    subscription_type = str(event.get("subscriptionType") or event.get("eventType") or "")
    property_name = str(event.get("propertyName") or "").strip().lower()
    property_value = str(event.get("propertyValue") or "").strip().lower().replace(" ", "")

    if subscription_type.startswith("deal.") and property_name in {"dealstage", "hs_deal_stage"}:
        if property_value in _CLOSED_WON_VALUES:
            deal = normalized.get("deal") or {}
            return {
                "outcome_type": "won",
                "external_record_id": deal.get("id") or str(event.get("objectId") or ""),
            }
        if property_value in _CLOSED_LOST_VALUES:
            deal = normalized.get("deal") or {}
            return {
                "outcome_type": "lost",
                "external_record_id": deal.get("id") or str(event.get("objectId") or ""),
            }
    return None


# Deal pipeline metadata cache (per org) — stage ids → isClosed/probability.
PIPELINES_CACHE_TTL_SEC = 300.0
_PIPELINES_CACHE: dict[str, tuple[float, Any]] = {}


def _cached_deal_pipelines(org_id: str, access_token: str) -> Any:
    """Return GET /crm/v3/pipelines/deals for the org, cached briefly. None when unreadable."""
    import time as _time

    from app.connectors.hubspot import list_deal_pipelines

    now = _time.monotonic()
    hit = _PIPELINES_CACHE.get(org_id)
    if hit and hit[0] > now:
        return hit[1]
    try:
        payload = list_deal_pipelines(access_token)
    except Exception as exc:  # noqa: BLE001
        logger.warning("hubspot_pipelines_read_failed org_id=%s err=%s", org_id, exc)
        return None
    _PIPELINES_CACHE[org_id] = (now + PIPELINES_CACHE_TTL_SEC, payload)
    return payload


def clear_pipelines_cache() -> None:
    _PIPELINES_CACHE.clear()


def is_dealstage_change_event(event: dict[str, Any]) -> bool:
    subscription_type = str(event.get("subscriptionType") or event.get("eventType") or "")
    property_name = str(event.get("propertyName") or "").strip().lower()
    return subscription_type.startswith("deal.") and property_name in {"dealstage", "hs_deal_stage"}


def resolve_hubspot_deal_outcome(
    event: dict[str, Any],
    normalized: dict[str, Any],
    *,
    org_id: str,
    access_token: str | None,
) -> dict[str, Any] | None:
    """Resolve won/lost from pipeline stage metadata (custom pipelines use numeric ids).

    Falls back to literal ``closedwon`` / ``closedlost`` only when no access token or
    pipeline metadata is available. Returns the mapping plus deal evidence (amount,
    currency, pipeline) or None when the stage is open / unknown.
    """
    if not is_dealstage_change_event(event):
        return None
    deal = normalized.get("deal") or {}
    deal_id = str(deal.get("id") or event.get("objectId") or "").strip()
    stage_id = str(event.get("propertyValue") or "").strip()
    if not access_token or not deal_id:
        return map_hubspot_event_to_crm_outcome(event, normalized)

    from app.connectors.hubspot_evidence import fetch_deal_evidence, resolve_stage_outcome

    pipelines = _cached_deal_pipelines(org_id, access_token)
    evidence: dict[str, Any] | None = None
    try:
        evidence = fetch_deal_evidence(access_token, deal_id, pipelines=pipelines)
    except Exception as exc:  # noqa: BLE001
        logger.warning("hubspot_deal_evidence_failed org_id=%s deal_id=%s err=%s", org_id, deal_id, exc)
    if pipelines is None and evidence is None:
        return map_hubspot_event_to_crm_outcome(event, normalized)
    pipeline_id = (evidence or {}).get("pipeline")
    stage = stage_id or str((evidence or {}).get("dealstage") or "")
    if pipelines is not None:
        outcome = resolve_stage_outcome(pipelines, pipeline_id, stage)
    else:
        outcome = str((evidence or {}).get("stage_outcome") or "open")
    if outcome not in {"won", "lost"}:
        return None
    return {
        "outcome_type": outcome,
        "external_record_id": deal_id,
        "stage_resolution": "pipeline_metadata" if pipelines is not None else "deal_flags",
        "deal_evidence": evidence,
    }


def _measure_deal_now(client: Any, org_id: str, deal_id: str, settings: Settings | None) -> int | None:
    """Re-measure ACTIONED Play results referencing this deal. Never breaks webhook processing."""
    try:
        from app.services.play_outcome_measurement import measure_record_now
    except Exception as exc:  # noqa: BLE001 — ImportError or partial deploy
        logger.debug("play_outcome_measurement_unavailable err=%s", exc)
        return None
    try:
        return int(
            measure_record_now(
                client,
                org_id,
                system="hubspot",
                record_type="deal",
                record_id=str(deal_id),
                settings=settings,
            )
            or 0
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("play_outcome_measure_now_failed org_id=%s deal_id=%s err=%s", org_id, deal_id, exc)
        return None


def maybe_emit_crm_outcome_from_hubspot_event(
    client: Any,
    *,
    org_id: str,
    event: dict[str, Any],
    normalized: dict[str, Any],
    access_token: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any] | None:
    """First production caller for ingest_crm_recommendation_outcome (Phase 5 precondition)."""
    mapped = resolve_hubspot_deal_outcome(event, normalized, org_id=org_id, access_token=access_token)
    if not mapped:
        return None
    ext_id = str(mapped.get("external_record_id") or "").strip()
    if not ext_id:
        logger.debug("hubspot_crm_outcome_skip_missing_object_id")
        return None
    from app.services.crm_outcome_capture_service import ingest_crm_recommendation_outcome

    evidence = mapped.get("deal_evidence") or {}
    metadata: dict[str, Any] = {
        "source": "hubspot_webhook",
        "subscriptionType": event.get("subscriptionType") or event.get("eventType"),
        "propertyName": event.get("propertyName"),
        "propertyValue": event.get("propertyValue"),
        "portalId": event.get("portalId"),
        "stage_resolution": mapped.get("stage_resolution") or "literal_stage_id",
        "amount": evidence.get("amount"),
        "currency": evidence.get("currency"),
        "pipeline": evidence.get("pipeline"),
        "closedate": evidence.get("closedate"),
    }
    # The independently fetched deal must agree with the webhook label.
    readback = None
    if (access_token and evidence.get("system") == "hubspot" and evidence.get("record_type") == "deal"
            and str(evidence.get("record_id")) == ext_id
            and evidence.get("stage_outcome") == mapped["outcome_type"]
            and evidence.get("dealstage") == str(event.get("propertyValue") or "")
            and evidence.get("observed_at")):
        readback = {"observed_at": evidence["observed_at"], "external_record_id": ext_id,
                    "outcome_type": mapped["outcome_type"], "connector_type": "hubspot",
                    "verification_method": "hubspot_deal_readback"}
    try:
        result = ingest_crm_recommendation_outcome(
            client,
            org_id=org_id,
            outcome_type=str(mapped["outcome_type"]),
            connector_type="hubspot",
            external_record_id=ext_id,
            metadata=metadata,
        )
        if readback and result.get("id"):
            # Only this internal readback path writes the service-role-only attestation.
            client.table("nexus_crm_verified_readbacks").insert({**readback, "id": result["id"], "org_id": org_id}).execute()
    except Exception as exc:  # noqa: BLE001
        logger.warning("hubspot_crm_outcome_emit_failed org_id=%s err=%s", org_id, exc)
        return None
    measured = _measure_deal_now(client, org_id, ext_id, settings)
    if measured is not None and isinstance(result, dict):
        result = {**result, "measuredVerifiedResults": measured}
    return result


def _resolve_triggered_by(
    client: Any,
    org_id: str,
    *,
    parameters: dict[str, Any] | None = None,
    workflow: dict[str, Any] | None = None,
) -> str | None:
    from app.services.automation_actor import configured_by_from_parameters, resolve_automation_actor

    return resolve_automation_actor(
        client,
        org_id,
        configured_by=configured_by_from_parameters(parameters),
        workflow_created_by=(workflow or {}).get("created_by"),
    )


def hubspot_event_id(event: dict[str, Any]) -> str | None:
    """HubSpot resends a failed delivery with the same ``eventId``."""
    value = event.get("eventId")
    return str(value) if value not in (None, "") else None


def find_hubspot_connector_by_portal(client: Any, portal_id: int | str) -> dict[str, Any] | None:
    """Resolve the one live connector for a HubSpot portal.

    Deleted or disconnected connectors never route events. When the same portal
    is connected in more than one org the event is ambiguous and is not fired.
    """
    from app.connectors.constants import is_connector_usable
    from app.core.sql_aggregates import fetch_all_rows

    hub_key = str(portal_id)
    # Every live HubSpot connector, paged in id order: a single select stops at the
    # PostgREST row cap (~1000), which could hide the match or a second org's
    # match and route the event to the wrong org instead of failing closed.
    rows = fetch_all_rows(
        lambda: client.table("connectors")
        .select("id,org_id,type,status,config,environment,deleted_at")
        .eq("type", "hubspot")
        .is_("deleted_at", "null")
        .order("id")
    )
    matches: list[dict[str, Any]] = []
    for row in rows:
        if row.get("deleted_at") or not is_connector_usable(row.get("status")):
            continue
        config = row.get("config") or {}
        if str(config.get("hub_id")) == hub_key:
            matches.append(dict(row))
    org_ids = {str(row.get("org_id")) for row in matches}
    if len(org_ids) > 1:
        logger.warning(
            "hubspot_trigger_portal_ambiguous portalId=%s org_count=%s connector_ids=%s",
            hub_key,
            len(org_ids),
            sorted(str(row.get("id")) for row in matches),
        )
        return None
    return matches[0] if matches else None


def get_hubspot_triggers(connector: dict[str, Any]) -> list[dict[str, Any]]:
    config = connector.get("config") or {}
    triggers = config.get("hubspot_triggers")
    return list(triggers) if isinstance(triggers, list) else []


def set_hubspot_triggers(
    client: Any,
    org_id: str,
    connector_id: str,
    triggers: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    row = (
        client.table("connectors")
        .select("config")
        .eq("id", connector_id)
        .eq("org_id", org_id)
        .limit(1)
        .execute()
    )
    if not row.data:
        raise ValueError("Connector not found")
    config = safe_normalize_stored_dict(row.data[0], key="config")
    config["hubspot_triggers"] = triggers
    client.table("connectors").update({"config": config}).eq("id", connector_id).eq("org_id", org_id).execute()
    return triggers


def _load_active_workflow(client: Any, org_id: str, workflow_id: str) -> dict[str, Any] | None:
    result = (
        client.table("workflow_defs")
        .select("id,name,org_id,status,definition,created_by")
        .eq("id", workflow_id)
        .eq("org_id", org_id)
        .limit(1)
        .execute()
    )
    if not result.data:
        return None
    workflow = dict(result.data[0])
    if (workflow.get("status") or "draft") != "active":
        return None
    return workflow


def _enrich_normalized_record(
    normalized: dict[str, Any],
    *,
    access_token: str,
    subscription_type: str,
) -> None:
    object_id = (normalized.get("hubspot_event") or {}).get("objectId")
    if not object_id:
        return
    try:
        if subscription_type.startswith("contact.") and normalized.get("contact"):
            record = get_contact(access_token, contact_id=str(object_id))
            normalized["contact"] = {
                "id": str(record.get("id") or object_id),
                "properties": record.get("properties") or {},
            }
        elif subscription_type.startswith("deal.") and normalized.get("deal"):
            record = get_deal(access_token, str(object_id))
            normalized["deal"] = {
                "id": str(record.get("id") or object_id),
                "properties": record.get("properties") or {},
            }
    except Exception as exc:  # noqa: BLE001
        logger.warning("hubspot_trigger_enrich_failed type=%s error=%s", subscription_type, exc)


async def start_workflow_from_hubspot(
    settings: Settings,
    *,
    org_id: str,
    workflow_id: str,
    parameters: dict[str, Any],
    connector_id: str,
    execution_service: ExecutionService | None = None,
    provider_event_id: str | None = None,
) -> dict[str, Any]:
    client = get_supabase_client(settings)
    workflow = _load_active_workflow(client, org_id, workflow_id)
    if not workflow:
        return {"workflow_id": workflow_id, "status": "skipped", "reason": "workflow_not_active"}

    definition = workflow.get("definition") or {"schema_version": "v1", "steps": []}
    triggered_by = _resolve_triggered_by(client, org_id, parameters=parameters, workflow=workflow)
    if not triggered_by:
        from app.services.automation_actor import NO_ACTOR_REASON

        return {"workflow_id": workflow_id, "status": "skipped", "reason": NO_ACTOR_REASON}
    from app.services.event_triggered_runs import start_event_triggered_run

    outcome = await start_event_triggered_run(
        settings,
        client,
        org_id=org_id,
        workflow_id=workflow_id,
        definition=definition,
        parameters=parameters,
        actor_id=triggered_by,
        trigger_type="hubspot",
        source="hubspot_trigger",
        execution_service=execution_service,
        provider_event_id=provider_event_id,
    )
    return {**outcome, "connector_id": connector_id}


async def process_hubspot_event_batch(
    settings: Settings,
    events: list[dict[str, Any]],
    *,
    execution_service: ExecutionService | None = None,
) -> list[dict[str, Any]]:
    """Process HubSpot webhook batch; returns per-workflow dispatch results."""
    client = get_supabase_client(settings)
    outcomes: list[dict[str, Any]] = []

    for event in events:
        portal_id = event.get("portalId")
        subscription_type = str(event.get("subscriptionType") or event.get("eventType") or "")
        property_name = event.get("propertyName")
        if portal_id is None or not subscription_type:
            continue

        connector = find_hubspot_connector_by_portal(client, portal_id)
        if not connector:
            logger.info("hubspot_trigger_no_connector portalId=%s", portal_id)
            continue

        org_id = str(connector["org_id"])
        connector_id = str(connector["id"])
        triggers = get_hubspot_triggers(connector)
        matching = [
            t
            for t in triggers
            if event_matches_trigger(
                t,
                subscription_type=subscription_type,
                property_name=str(property_name) if property_name is not None else None,
            )
        ]

        normalized = normalize_hubspot_event(event)
        access_token: str | None = None
        token_err: str | None = None
        token_loaded = False

        def _load_token() -> tuple[str | None, str | None]:
            try:
                return ensure_hubspot_access_token(
                    client,
                    org_id,
                    connector_id,
                    settings,
                    environment_name=connector.get("environment"),
                    validate_remote=False,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("hubspot_trigger_token_failed org_id=%s err=%s", org_id, exc)
                return None, str(exc)

        if is_dealstage_change_event(event):
            access_token, token_err = _load_token()
            token_loaded = True
        # Phase 5 precondition: emit CRM outcomes even when no workflow triggers match
        crm_emit = maybe_emit_crm_outcome_from_hubspot_event(
            client,
            org_id=org_id,
            event=event,
            normalized=normalized,
            access_token=access_token,
            settings=settings,
        )
        if not crm_emit and is_dealstage_change_event(event):
            # Open-stage moves still change pipeline evidence for Play results.
            deal_id = str((normalized.get("deal") or {}).get("id") or event.get("objectId") or "").strip()
            if deal_id:
                _measure_deal_now(client, org_id, deal_id, settings)
        if crm_emit:
            logger.info(
                "hubspot_crm_outcome_emitted org_id=%s outcome=%s id=%s",
                org_id,
                crm_emit.get("outcomeType"),
                crm_emit.get("id"),
            )
            outcomes.append(
                {
                    "crm_outcome": crm_emit,
                    "connector_id": connector_id,
                    "status": "crm_outcome_recorded",
                }
            )

        if not matching:
            continue

        if not token_loaded:
            access_token, token_err = _load_token()
        if access_token:
            _enrich_normalized_record(
                normalized,
                access_token=access_token,
                subscription_type=subscription_type,
            )
        elif token_err:
            normalized["hubspot_token_error"] = token_err

        provider_event_id = hubspot_event_id(event)
        for trigger in matching:
            workflow_id = str(trigger["workflow_id"])
            parameters = {**normalized, "trigger": dict(trigger)}
            result = await start_workflow_from_hubspot(
                settings,
                org_id=org_id,
                workflow_id=workflow_id,
                parameters=parameters,
                connector_id=connector_id,
                execution_service=execution_service,
                provider_event_id=provider_event_id,
            )
            outcomes.append(result)

    return outcomes


def ensure_default_hubspot_triggers_after_oauth(
    client: Any,
    org_id: str,
    connector_id: str,
    settings: Settings,
) -> None:
    """Bind demo workflow on first HubSpot connect when org seed configured it."""
    _ = settings
    existing_row = (
        client.table("connectors")
        .select("config")
        .eq("id", connector_id)
        .eq("org_id", org_id)
        .limit(1)
        .execute()
    )
    if existing_row.data and get_hubspot_triggers(dict(existing_row.data[0])):
        return

    org = client.table("organizations").select("settings").eq("id", org_id).limit(1).execute()
    if not org.data:
        return
    settings_row = org.data[0].get("settings") or {}
    onboarding = settings_row.get("onboarding") if isinstance(settings_row, dict) else {}
    if not isinstance(onboarding, dict):
        return

    workflow_id = onboarding.get("demo_hubspot_workflow_id")
    if not workflow_id:
        return

    triggers = [
        {
            "id": str(uuid.uuid4()),
            "event": "contact.creation",
            "workflow_id": str(workflow_id),
            "active": True,
            "label": "New lead (demo)",
        }
    ]
    set_hubspot_triggers(client, org_id, connector_id, triggers)
    logger.info(
        "hubspot_demo_trigger_installed org_id=%s connector_id=%s workflow_id=%s",
        org_id,
        connector_id,
        workflow_id,
    )


def on_hubspot_connector_connected(
    client: Any,
    org_id: str,
    connector_id: str,
    settings: Settings,
) -> None:
    """After OAuth: sync app subscriptions (platform) and optional per-org demo bindings."""
    try:
        ensure_app_event_subscriptions(settings)
    except Exception as exc:  # noqa: BLE001
        logger.warning("hubspot_app_subscriptions_sync_failed error=%s", exc)
    try:
        ensure_default_hubspot_triggers_after_oauth(client, org_id, connector_id, settings)
    except Exception as exc:  # noqa: BLE001
        logger.warning("hubspot_default_triggers_failed org_id=%s error=%s", org_id, exc)
    try:
        from app.services.marketing_workflow_service import on_marketing_connectors_updated

        on_marketing_connectors_updated(client, org_id, settings)
    except Exception as exc:  # noqa: BLE001
        logger.warning("marketing_workflow_setup_failed org_id=%s error=%s", org_id, exc)
    try:
        from app.services.council_workflow_service import on_council_workflow_org_ready

        on_council_workflow_org_ready(client, org_id, settings)
    except Exception as exc:  # noqa: BLE001
        logger.warning("council_workflow_setup_failed org_id=%s error=%s", org_id, exc)
