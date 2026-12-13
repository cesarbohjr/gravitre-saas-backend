"""Unified marketplace install orchestration (MKT-7.1)."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from app.billing.service import get_plan_for_org
from app.marketplace.schemas import (
    AgentAssetConfig,
    CapabilityPackageAssetConfig,
    ConnectorConfigAssetConfig,
    DashboardPackAssetConfig,
    DatasetPackAssetConfig,
    DepartmentPackAssetConfig,
    KnowledgePackAssetConfig,
    OutcomePackAssetConfig,
    MarketplaceValidationError,
    PlayAssetConfig,
    RequiredConnectorRef,
    WorkflowAssetConfig,
    parse_asset_config,
    validate_install_variables,
    validate_required_connectors,
)
from app.marketplace.counters import increment_marketplace_counter
from app.marketplace.variables import VariableResolutionError, resolve_variables
from app.operators.repository import create_operator, list_operators
from app.core.safe_dict import safe_normalize_stored_dict
from app.services.agent_tool_permissions import default_demo_scopes_for_system, upsert_agent_tool_permission
from app.services.department_pack_catalog import get_pack_spec, pack_seed_id
from app.services.vertical_workflow_helper import ensure_active_workflow_version
from app.workflows.audit import write_audit_event
from app.workflows.constants import SCHEMA_VERSION

logger = logging.getLogger(__name__)

AUDIT_ASSET_INSTALLED = "marketplace.asset.installed"
RESOURCE_TYPE_MARKETPLACE_ASSET = "marketplace_asset"


class MarketplaceError(Exception):
    code = "MARKETPLACE_ERROR"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        blockers: list[dict[str, Any]] | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        if code:
            self.code = code
        self.blockers = blockers or []
        self.details = details or {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _is_missing_table_error(error: Exception | None) -> bool:
    if error is None:
        return False
    message = str(error).lower()
    return "does not exist" in message or ("relation" in message and "does not exist" in message)


def marketplace_entity_id(org_id: str, asset_id: str, label: str) -> str:
    return pack_seed_id(org_id, f"marketplace:{asset_id}:{label}")


def _active_connector_types(client: Any, org_id: str, *, environment_name: str) -> set[str]:
    result = (
        client.table("connectors")
        .select("type")
        .eq("org_id", org_id)
        .eq("status", "active")
        .execute()
    )
    types = {str(row["type"]) for row in (result.data or []) if row.get("type")}
    if environment_name:
        try:
            env_result = (
                client.table("connectors")
                .select("type")
                .eq("org_id", org_id)
                .eq("status", "active")
                .eq("environment", environment_name)
                .execute()
            )
            types.update(str(row["type"]) for row in (env_result.data or []) if row.get("type"))
        except Exception as exc:
            if not _is_missing_table_error(exc):
                message = str(exc).lower()
                if "42703" not in message and "environment" not in message:
                    raise
    return types


def _staged_connector_types(client: Any, org_id: str, *, environment_name: str) -> set[str]:
    """Connectors pre-staged by template install (needs_connection / pending_auth)."""
    staged_statuses = ["needs_connection", "pending_auth", "pending"]
    types: set[str] = set()
    try:
        result = (
            client.table("connectors")
            .select("type,status")
            .eq("org_id", org_id)
            .in_("status", staged_statuses)
            .execute()
        )
        types = {str(row["type"]) for row in (result.data or []) if row.get("type")}
        if environment_name:
            env_result = (
                client.table("connectors")
                .select("type,status")
                .eq("org_id", org_id)
                .in_("status", staged_statuses)
                .eq("environment", environment_name)
                .execute()
            )
            types.update(str(row["type"]) for row in (env_result.data or []) if row.get("type"))
    except Exception as exc:
        if not _is_missing_table_error(exc):
            message = str(exc).lower()
            if "42703" not in message and "environment" not in message and "needs_connection" not in message:
                raise
    return types


def _find_active_connector_id(
    client: Any,
    org_id: str,
    connector_type: str,
    *,
    environment_name: str = "production",
) -> str | None:
    for env in {environment_name, "production", "default"}:
        result = (
            client.table("connectors")
            .select("id")
            .eq("org_id", org_id)
            .eq("type", connector_type)
            .eq("status", "active")
            .eq("environment", env)
            .limit(1)
            .execute()
        )
        if result.data:
            return str(result.data[0]["id"])
    result = (
        client.table("connectors")
        .select("id")
        .eq("org_id", org_id)
        .eq("type", connector_type)
        .eq("status", "active")
        .limit(1)
        .execute()
    )
    if not result.data:
        return None
    return str(result.data[0]["id"])


def org_connector_types(client: Any, org_id: str, *, environment_name: str) -> tuple[set[str], set[str]]:
    """(active, staged) connector types for an org — the inputs every asset check shares."""
    return (
        _active_connector_types(client, org_id, environment_name=environment_name),
        _staged_connector_types(client, org_id, environment_name=environment_name),
    )


def validate_connectors_for_asset(
    client: Any,
    org_id: str,
    required_connectors: list[RequiredConnectorRef] | list[dict[str, Any]],
    *,
    environment_name: str = "production",
    settings: Any | None = None,
    probe_apollo_discovery: bool = True,
    active_types: set[str] | None = None,
    staged_types: set[str] | None = None,
    asset: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return ``{can_install, blockers, checklist}`` (MKT-9.1 shape).

    ``active_types`` / ``staged_types`` let list callers (marketplace browse)
    load the org's connector types once and reuse them for every row; without
    them each call costs four connector queries.
    """
    refs: list[RequiredConnectorRef]
    if not required_connectors:
        refs = []
    elif isinstance(required_connectors[0], RequiredConnectorRef):
        refs = list(required_connectors)  # type: ignore[arg-type]
    else:
        refs = validate_required_connectors(required_connectors)  # type: ignore[arg-type]
    if not refs:
        active: set[str] = set()
        staged: set[str] = set()
    else:
        active = (
            active_types
            if active_types is not None
            else _active_connector_types(client, org_id, environment_name=environment_name)
        )
        staged = (
            staged_types
            if staged_types is not None
            else _staged_connector_types(client, org_id, environment_name=environment_name)
        )
    blockers: list[dict[str, Any]] = []
    checklist: list[dict[str, Any]] = []
    for req in refs:
        connected = req.connector_type in active
        needs_connection = (not connected) and req.connector_type in staged
        action_url = req.connect_path or f"/connectors?type={req.connector_type}"
        # Broader "connected" for capability labeling: healthy/error may still have credentials
        if not connected and str(req.connector_type).lower() == "apollo":
            try:
                rows = (
                    client.table("connectors")
                    .select("id, type, status")
                    .eq("org_id", org_id)
                    .eq("type", "apollo")
                    .is_("deleted_at", "null")
                    .limit(3)
                    .execute()
                )
                for row in rows.data or []:
                    st = str(row.get("status") or "").lower()
                    if st not in {"needs_connection", "pending_auth", "pending", "deleted"}:
                        connected = True
                        break
            except Exception:  # noqa: BLE001
                pass
        item: dict[str, Any] = {
            "connectorType": req.connector_type,
            "label": req.label or req.connector_type,
            "required": req.required,
            "connected": connected,
            "needsConnection": needs_connection,
            "status": "connected" if connected else ("needs_connection" if needs_connection else "missing"),
            "connectPath": action_url,
            "action_url": action_url,
            "ready": connected or not req.required,
            "requirementNote": (req.requirement_note or "").strip() or None,
        }
        # Proactive Apollo discovery probe when connected (setup-time warning)
        if (
            probe_apollo_discovery
            and connected
            and str(req.connector_type).lower() == "apollo"
            and settings is not None
        ):
            try:
                from app.connectors.apollo_discovery_capability import (
                    APOLLO_DISCOVERY_REQUIREMENT_NOTE,
                    APOLLO_DISCOVERY_USER_MESSAGE,
                    probe_apollo_discovery_capabilities,
                )
                from app.connectors.repository import get_connector_by_type

                conn = get_connector_by_type(
                    client, org_id, "apollo", environment_name=environment_name
                )
                # Prefer any non-deleted apollo row when status flipped to error
                if not conn:
                    rows = (
                        client.table("connectors")
                        .select("id, type, status")
                        .eq("org_id", org_id)
                        .eq("type", "apollo")
                        .is_("deleted_at", "null")
                        .limit(1)
                        .execute()
                    )
                    conn = (rows.data or [None])[0]
                if conn and conn.get("id"):
                    probe = probe_apollo_discovery_capabilities(
                        client,
                        org_id,
                        str(conn["id"]),
                        settings,
                        environment_name=environment_name,
                    )
                    item["requirementNote"] = item.get("requirementNote") or APOLLO_DISCOVERY_REQUIREMENT_NOTE
                    item["discoveryProbe"] = {
                        "probed": probe.get("probed"),
                        "planLimited": probe.get("planLimited"),
                        "searchPeople": probe.get("searchPeople"),
                        "searchCompanies": probe.get("searchCompanies"),
                    }
                    if probe.get("planLimited"):
                        item["discoveryLimitation"] = APOLLO_DISCOVERY_USER_MESSAGE
                        item["warning"] = APOLLO_DISCOVERY_USER_MESSAGE
                    elif probe.get("probed") and (
                        probe.get("searchPeople") is False or probe.get("searchCompanies") is False
                    ):
                        item["discoveryLimitation"] = APOLLO_DISCOVERY_USER_MESSAGE
            except Exception:  # noqa: BLE001
                if not item.get("requirementNote"):
                    from app.connectors.apollo_discovery_capability import APOLLO_DISCOVERY_REQUIREMENT_NOTE

                    item["requirementNote"] = APOLLO_DISCOVERY_REQUIREMENT_NOTE
        elif str(req.connector_type).lower() == "apollo" and not item.get("requirementNote"):
            from app.connectors.apollo_discovery_capability import APOLLO_DISCOVERY_REQUIREMENT_NOTE

            item["requirementNote"] = APOLLO_DISCOVERY_REQUIREMENT_NOTE

        checklist.append(item)
        if req.required and not connected:
            blockers.append(
                {
                    "connector": req.connector_type,
                    "reason": (
                        f"{req.label or req.connector_type} is staged — complete connection"
                        if needs_connection
                        else f"{req.label or req.connector_type} is not connected"
                    ),
                    "action_url": action_url,
                    "needsConnection": needs_connection,
                }
            )
    profile = {}
    if asset and asset.get("asset_type") == "ai_agent":
        from app.services.agent_connector_profile import load_profile

        profile["connectorProfile"] = load_profile(client, org_id, asset, environment_name=environment_name)
    return {
        **profile,
        "can_install": len(blockers) == 0,
        "blockers": blockers,
        "checklist": checklist,
    }


def fetch_marketplace_asset(client: Any, asset_ref: str) -> dict[str, Any]:
    """Load asset by UUID or slug."""
    try:
        query = client.table("marketplace_assets").select("*")
        if _looks_like_uuid(asset_ref):
            query = query.eq("id", asset_ref)
        else:
            query = query.eq("slug", asset_ref)
        result = query.limit(1).execute()
    except Exception as exc:
        if _is_missing_table_error(exc):
            raise MarketplaceError("Marketplace assets are not available", code="NOT_AVAILABLE") from exc
        raise
    if not result.data:
        raise MarketplaceError("Marketplace asset not found", code="NOT_FOUND")
    return dict(result.data[0])


def _looks_like_uuid(value: str) -> bool:
    try:
        import uuid

        uuid.UUID(str(value))
        return True
    except ValueError:
        return False


def _assert_asset_installable(asset: dict[str, Any]) -> None:
    if asset.get("status") != "published":
        raise MarketplaceError("Asset is not published", code="NOT_PUBLISHED")
    if asset.get("visibility") not in {"public", "internal", "private"}:
        raise MarketplaceError("Asset visibility is invalid", code="VALIDATION_ERROR")


def _assert_asset_org_scope(asset: dict[str, Any], org_id: str) -> None:
    """The service client bypasses RLS; enforce tenant scope before any probes.

    Public catalog assets are shared. Internal/private assets may only be
    previewed or installed by their owning organization, including force paths.
    """
    if asset.get("visibility") == "public":
        return
    if not org_id or str(asset.get("org_id") or "") != org_id:
        raise MarketplaceError("Marketplace asset not found", code="NOT_FOUND")


def _assert_enrichment_snapshot_published(client: Any, asset: dict[str, Any]) -> None:
    """An interrupted seed cannot activate an unpublished enrichment snapshot."""
    config = safe_normalize_stored_dict(asset.get("config"))
    nested = safe_normalize_stored_dict(config.get("config"))
    if asset.get("asset_type") != "ai_agent" or not ({"agency_enrichment", "paid_media_guidance", "operations_guidance", "software_guidance"} & nested.keys()):
        return
    rows = (
        client.table("marketplace_asset_versions").select("*")
        .eq("asset_id", asset["id"]).eq("version_number", int(asset.get("current_version") or 1))
        .limit(1).execute()
    ).data
    fields = ("config", "required_connectors", "required_permissions", "install_variables")
    if not rows or not rows[0].get("published_at") or any(rows[0].get(k) != asset.get(k) for k in fields):
        raise MarketplaceError("Enrichment snapshot publication is incomplete", code="NOT_PUBLISHED")


def _resolve_agent_install_version(client: Any, asset: dict[str, Any], version_number: int | None) -> dict[str, Any]:
    """Select a published prior agent snapshot without changing the shared listing.

    Entitlement is checked on the current listing before calling this helper;
    snapshot config can never downgrade pricing or change tenant visibility.
    """
    if version_number is None:
        _assert_enrichment_snapshot_published(client, asset)
        return asset
    current = int(asset.get("current_version") or 1)
    if type(version_number) is not int or version_number < 1 or version_number > current:
        raise MarketplaceError("Invalid or unpublished asset version", code="VALIDATION_ERROR")
    if asset.get("asset_type") != "ai_agent":
        raise MarketplaceError("Version selection is supported for agent installs only", code="VALIDATION_ERROR")
    if version_number == current:
        _assert_enrichment_snapshot_published(client, asset)
        return asset
    rows = (
        client.table("marketplace_asset_versions").select("*")
        .eq("asset_id", asset["id"]).eq("version_number", version_number).limit(1).execute()
    ).data
    if not rows or not rows[0].get("published_at"):
        raise MarketplaceError("Published asset version not found", code="NOT_FOUND")
    snapshot = rows[0]
    return {
        **asset, "current_version": version_number,
        "config": snapshot.get("config") or {},
        "required_connectors": snapshot.get("required_connectors") or [],
        "required_permissions": snapshot.get("required_permissions") or [],
        "install_variables": snapshot.get("install_variables") or [],
    }


def _resolve_asset_payload(
    asset: dict[str, Any],
    install_values: dict[str, str] | None,
) -> dict[str, Any]:
    declared = validate_install_variables(asset.get("install_variables"))
    merged_values = install_values or {}
    try:
        config = resolve_variables(asset.get("config") or {}, merged_values, declared=declared)
    except VariableResolutionError as exc:
        raise MarketplaceError(
            exc.message,
            code="INSTALL_VARIABLES_INVALID",
            details={"errors": exc.errors},
        ) from exc
    return {
        "config": config,
        "declared_variables": declared,
    }


def _check_plan_limits(
    client: Any, org_id: str, asset_type: str, *, replacing_operator_id: str | None = None,
) -> None:
    from app.billing.entitlement_service import PlanLimitExceededError

    plan = get_plan_for_org(client, org_id)
    if asset_type in {"ai_agent", "department_pack", "outcome_pack"}:
        limit = plan.get("agents_limit")
        operators = list_operators(client, org_id)
        current = len(operators)
        if replacing_operator_id and any(str(item.get("id")) == replacing_operator_id for item in operators):
            current -= 1
        if limit is not None and current >= int(limit):
            raise PlanLimitExceededError(
                limit_type="agent_count",
                current=current,
                max_allowed=int(limit),
            )
    if asset_type in {"workflow", "department_pack", "play", "outcome_pack"}:
        limit = plan.get("workflows_limit")
        if limit is not None:
            # Soft-deactivate archives workflow_defs on uninstall (STA-309); archived
            # rows must not consume plan capacity or reinstall forever 402s.
            result = (
                client.table("workflow_defs")
                .select("id")
                .eq("org_id", org_id)
                .neq("status", "archived")
                .execute()
            )
            current = len(result.data or [])
            if current >= int(limit):
                raise PlanLimitExceededError(
                    limit_type="workflow_count",
                    current=current,
                    max_allowed=int(limit),
                )


def _resolve_workflow_steps(
    steps: list[dict[str, Any]],
    *,
    agent_ids: dict[str, str],
    connector_ids: dict[str, str | None],
) -> list[dict[str, Any]]:
    resolved: list[dict[str, Any]] = []
    for step in steps:
        requires = step.get("requires_connector")
        if requires and not connector_ids.get(str(requires)):
            continue
        row: dict[str, Any] = {
            "id": step["id"],
            "name": step["name"],
            "type": step["type"],
        }
        if step.get("config"):
            config = safe_normalize_stored_dict(step, key="config")
            if requires and connector_ids.get(str(requires)):
                config["connector_id"] = connector_ids[str(requires)]
            row["config"] = config
        if step.get("metadata"):
            metadata = safe_normalize_stored_dict(step, key="metadata")
            agent_seed = metadata.pop("agent_seed", None)
            if agent_seed:
                agent_id = agent_ids.get(str(agent_seed))
                if agent_id:
                    metadata["agent_id"] = agent_id
                else:
                    # Keep seed for builder hydrate when companion agents install later.
                    metadata["agent_seed"] = agent_seed
            next_agent_seed = metadata.pop("next_agent_seed", None)
            if next_agent_seed:
                next_agent_id = agent_ids.get(str(next_agent_seed))
                if next_agent_id:
                    metadata["next_agent_id"] = next_agent_id
                else:
                    metadata["next_agent_seed"] = next_agent_seed
            row["metadata"] = metadata
        if step.get("requires_connector"):
            row["requires_connector"] = step["requires_connector"]
        resolved.append(row)
    if not resolved:
        resolved.append({"id": "overview", "name": "Overview", "type": "noop"})
    return resolved


def _mirror_agent_row(
    client: Any,
    org_id: str,
    *,
    agent_id: str,
    config: AgentAssetConfig,
    asset_id: str,
) -> None:
    client.table("agents").upsert(
        {
            "id": agent_id,
            "org_id": org_id,
            "name": config.name,
            "purpose": config.purpose,
            "role": config.role,
            "department": config.department,
            "model": config.model,
            "capabilities": config.capabilities,
            "systems": config.systems,
            "guardrails": config.guardrails,
            "config": {**(config.config or {}), "marketplaceAssetId": asset_id},
            "status": "active",
        },
        on_conflict="id",
    ).execute()


def _install_ai_agent(
    client: Any,
    org_id: str,
    asset: dict[str, Any],
    config: AgentAssetConfig,
    *,
    actor_id: str,
    environment_name: str,
) -> dict[str, Any]:
    seed = config.seed_label or "agent"
    entity_id = marketplace_entity_id(org_id, str(asset["id"]), seed)
    # Reinstall/upgrade/rollback replaces the same agent. Preserve any admin
    # reductions or revocations rather than re-granting demo connector scopes.
    existing = (
        client.table("operators").select("id").eq("id", entity_id)
        .eq("org_id", org_id).limit(1).execute()
    )
    operator = create_operator(
        client,
        org_id,
        {
            "id": entity_id,
            "name": config.name,
            "description": config.purpose,
            "role": config.role,
            "capabilities": config.capabilities,
            "config": {**(config.config or {}), "marketplaceAssetId": asset["id"]},
            "allowed_environments": [environment_name],
            "status": "active",
        },
        created_by=actor_id,
    )
    _mirror_agent_row(client, org_id, agent_id=entity_id, config=config, asset_id=str(asset["id"]))
    for system in (() if existing.data else config.systems):
        upsert_agent_tool_permission(
            client,
            org_id,
            entity_id,
            connector_id=None,
            connector_type=str(system),
            scopes=default_demo_scopes_for_system(str(system)),
            granted_by=actor_id,
        )
    return {
        "entityType": "operator",
        "entityId": entity_id,
        "operatorId": operator["id"],
        "agentId": entity_id,
    }


def _agent_seeds_from_steps(steps: list[dict[str, Any]]) -> list[str]:
    seeds: list[str] = []
    seen: set[str] = set()
    for step in steps:
        metadata = step.get("metadata") if isinstance(step.get("metadata"), dict) else {}
        for key in ("agent_seed", "next_agent_seed"):
            seed = metadata.get(key)
            if not seed:
                continue
            text = str(seed).strip()
            if text and text not in seen:
                seen.add(text)
                seeds.append(text)
    return seeds


def _find_org_agent_id_by_seed(client: Any, org_id: str, seed: str) -> str | None:
    slug = seed[6:] if seed.startswith("agent:") else seed
    try:
        rows = (
            client.table("agents")
            .select("id, name, config")
            .eq("org_id", org_id)
            .limit(200)
            .execute()
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("marketplace agent seed lookup failed: %s", exc)
        return None
    for row in rows.data or []:
        agent_id = str(row.get("id") or "")
        if not agent_id:
            continue
        config = row.get("config") if isinstance(row.get("config"), dict) else {}
        cfg_slug = str(
            config.get("marketplaceSlug")
            or config.get("slug")
            or config.get("marketplace_slug")
            or ""
        ).strip()
        if cfg_slug and cfg_slug in {slug, seed}:
            return agent_id
        name = str(row.get("name") or "").strip().lower().replace(" ", "-")
        if name and name == slug.lower():
            return agent_id
    return None


def _catalog_agent_config_for_seed(seed: str) -> AgentAssetConfig | None:
    """Resolve starter-agent config from seed catalog when companion agents are needed."""
    slug = seed[6:] if seed.startswith("agent:") else seed
    try:
        from app.marketplace.seed_catalog import _ai_agents
    except Exception as exc:  # noqa: BLE001
        logger.debug("marketplace seed catalog unavailable: %s", exc)
        return None
    for asset in _ai_agents():
        if str(getattr(asset, "slug", "") or "") != slug:
            continue
        config = getattr(asset, "config", None) or {}
        if not isinstance(config, dict):
            continue
        try:
            return AgentAssetConfig.model_validate(config)
        except Exception as exc:  # noqa: BLE001
            logger.debug("marketplace companion agent config invalid slug=%s err=%s", slug, exc)
            return None
    return None


def _ensure_agents_for_workflow_steps(
    client: Any,
    org_id: str,
    steps: list[dict[str, Any]],
    *,
    actor_id: str,
    environment_name: str,
    parent_asset: dict[str, Any],
) -> dict[str, str]:
    """Create/bind org agents for ``agent_seed`` values on workflow steps."""
    agent_ids: dict[str, str] = {}
    parent_id = str(parent_asset.get("id") or "")
    for seed in _agent_seeds_from_steps(steps):
        existing = _find_org_agent_id_by_seed(client, org_id, seed)
        if existing:
            agent_ids[seed] = existing
            continue
        catalog = _catalog_agent_config_for_seed(seed)
        slug = seed[6:] if seed.startswith("agent:") else seed
        if catalog is None:
            catalog = AgentAssetConfig(
                name=slug.replace("-", " ").title(),
                purpose=f"Supports {parent_asset.get('title') or parent_asset.get('slug') or 'marketplace'} workflows.",
                role="Analyst",
                department=str(parent_asset.get("department") or "Operations"),
                systems=[],
                capabilities=[],
                seed_label=seed if seed.startswith("agent:") else f"agent:{slug}",
                config={"marketplaceSlug": slug, "slug": slug},
            )
        else:
            cfg = dict(catalog.config or {})
            cfg.setdefault("marketplaceSlug", slug)
            cfg.setdefault("slug", slug)
            catalog = catalog.model_copy(update={"config": cfg, "seed_label": catalog.seed_label or seed})

        # Stable id per parent asset + seed so reinstalls bind the same agent.
        companion_asset = {
            "id": parent_id or slug,
            "slug": str(parent_asset.get("slug") or slug),
        }
        installed = _install_ai_agent(
            client,
            org_id,
            companion_asset,
            catalog,
            actor_id=actor_id,
            environment_name=environment_name,
        )
        agent_id = str(installed.get("agentId") or installed.get("entityId") or "")
        if agent_id:
            agent_ids[seed] = agent_id
            agent_ids[f"agent:{slug}"] = agent_id
            agent_ids[slug] = agent_id
    return agent_ids


def _install_workflow_entity(
    client: Any,
    org_id: str,
    asset: dict[str, Any],
    config: WorkflowAssetConfig,
    *,
    actor_id: str,
    environment_name: str,
    agent_ids: dict[str, str] | None = None,
    connector_ids: dict[str, str | None] | None = None,
    workflow_label: str = "workflow",
    play_workflow: bool = False,
) -> dict[str, Any]:
    """``play_workflow`` marks a Play's workflow, whether the Play came alone or in an Outcome Pack."""
    play_workflow = play_workflow or asset.get("asset_type") == "play"
    workflow_id = marketplace_entity_id(org_id, str(asset["id"]), workflow_label)
    resolved_agent_ids = dict(agent_ids or {})
    if not resolved_agent_ids:
        resolved_agent_ids.update(
            _ensure_agents_for_workflow_steps(
                client,
                org_id,
                list(config.steps),
                actor_id=actor_id,
                environment_name=environment_name,
                parent_asset=asset,
            )
        )
    steps = _resolve_workflow_steps(
        config.steps,
        agent_ids=resolved_agent_ids,
        connector_ids=connector_ids or {},
    )
    if asset.get("asset_type") == "outcome_pack":
        for step in steps:
            if step.get("type") == "agent":
                step.setdefault("metadata", {}).setdefault("briefing_from_steps", True)
    from app.marketplace.pack_prewiring import (
        definition_with_sequential_graph,
        materialize_pack_canvas_graph,
    )
    from app.workflows.binding_validation import assert_bindings_valid

    definition = definition_with_sequential_graph(
        steps,
        schema_version=config.schema_version or SCHEMA_VERSION,
    )
    # Same declared set as the install-ready gate: install variables, plus a Play's
    # per-run runtime inputs ($TICKET_ID, ...), which are supplied at run time.
    from app.marketplace.install_ready import _declared_install_keys

    declared = _declared_install_keys(asset)
    assert_bindings_valid(definition, declared_parameters=declared)
    workflow_config = {"marketplaceAssetId": asset["id"]}
    if asset.get("asset_type") == "outcome_pack":
        from app.marketplace.marketplace3.certification_store import outcome_pack_config_digest
        workflow_config["marketplaceConfigDigest"] = outcome_pack_config_digest(asset["config"])
        if workflow_label and workflow_label.startswith("play:"):
            workflow_config["marketplacePlayKey"] = workflow_label.removeprefix("play:")
    from app.marketplace.workflow_contract import steps_to_rich_contract

    contract_nodes, contract_edges = steps_to_rich_contract(steps)

    client.table("workflow_defs").upsert(
        {
            "id": workflow_id,
            "org_id": org_id,
            "name": config.name,
            "description": config.description,
            "status": "active",
            "schema_version": config.schema_version or SCHEMA_VERSION,
            "definition": definition,
            "config": workflow_config,
        },
        on_conflict="id",
    ).execute()

    client.table("workflows").upsert(
        {
            "id": workflow_id,
            "org_id": org_id,
            "name": config.name,
            "description": config.description,
            "status": "active",
            "environment": environment_name,
            "nodes": contract_nodes,
            "edges": contract_edges,
            "config": workflow_config,
        },
        on_conflict="id",
    ).execute()

    # Phase 2: materialize canvas tables so install is fully pre-wired, not hydrate-only.
    materialize_pack_canvas_graph(
        client,
        org_id=org_id,
        workflow_id=workflow_id,
        environment_name=environment_name,
        steps=steps,
        created_by=actor_id,
        declared_parameters=declared,
    )

    try:
        ensure_active_workflow_version(
            client,
            org_id,
            workflow_id,
            definition,
            environment_name=environment_name,
            actor_id=actor_id,
            # A Play's writes run under approval: never install it with the zero-approval demo policy.
            demo_execute_policy=not play_workflow,
        )
    except Exception as exc:  # noqa: BLE001 — install must succeed even if versioning fails
        if play_workflow:
            # A Play without an active version could never start, and the approval
            # policy comes with that version: fail the install instead of reporting success.
            logger.error("marketplace_play_version_failed workflow_id=%s err=%s", workflow_id, exc)
            raise MarketplaceError("The Play's workflow version could not be created",
                                   code="INSTALL_FAILED") from exc
        logger.warning(
            "marketplace_workflow_version_skipped workflow_id=%s err=%s",
            workflow_id,
            exc,
        )
    companion_ids = [
        resolved_agent_ids[seed]
        for seed in _agent_seeds_from_steps(list(config.steps))
        if seed in resolved_agent_ids
    ]
    # de-dupe while preserving order
    seen_ids: set[str] = set()
    agent_id_list: list[str] = []
    for aid in companion_ids:
        if aid in seen_ids:
            continue
        seen_ids.add(aid)
        agent_id_list.append(aid)
    return {
        "entityType": "workflow",
        "entityId": workflow_id,
        "workflowId": workflow_id,
        "agentIds": agent_id_list,
    }


def _install_play_asset(
    client: Any,
    org_id: str,
    asset: dict[str, Any],
    config: PlayAssetConfig,
    *,
    actor_id: str,
    environment_name: str,
    connector_ids: dict[str, str | None],
    agent_ids: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Install a Marketplace Play onto Gravitre's canonical workflow + Play runtime.

    The Marketplace never becomes an execution engine. The Play's steps are
    materialized as a normal workflow, then bound into the existing Play runtime.
    Install starts in OBSERVE mode so action authority is earned separately.
    """
    from app.plays.catalog import get_platform_play
    from app.plays.workflow_bindings import bind_play_to_workflow

    platform_play = get_platform_play(config.key)
    if platform_play is None:
        raise MarketplaceError(
            f"Marketplace Play {config.key!r} is not registered in the canonical Play catalog",
            code="PLAY_NOT_REGISTERED",
            details={"playKey": config.key, "executionAuthority": "canonical_workflow_runtime"},
        )

    workflow_result = _install_workflow_entity(
        client,
        org_id,
        asset,
        WorkflowAssetConfig(
            schema_version=SCHEMA_VERSION,
            name=config.name,
            description=config.description,
            steps=config.workflow_steps,
        ),
        actor_id=actor_id,
        environment_name=environment_name,
        agent_ids=agent_ids,
        connector_ids=connector_ids,
        workflow_label=f"play:{config.key}",
        play_workflow=True,
    )
    workflow_id = str(workflow_result["workflowId"])
    binding = bind_play_to_workflow(
        client,
        org_id,
        play_key=config.key,
        workflow_id=workflow_id,
        actor_id=actor_id,
        environment_name=environment_name,
    )

    certification_config = {}
    if asset.get("asset_type") == "outcome_pack":
        from app.marketplace.marketplace3.certification_store import outcome_pack_config_digest
        certification_config["marketplaceConfigDigest"] = outcome_pack_config_digest(asset["config"])
    installation_payload = {
        "org_id": org_id,
        "play_key": platform_play.key,
        "play_version": platform_play.version,
        "environment_name": environment_name,
        "operating_mode": "OBSERVE",
        "status": "ready",
        "configuration": {
            "marketplaceAssetId": str(asset["id"]),
            "marketplaceSlug": asset.get("slug"),
            **certification_config,
            "trigger": config.trigger,
            "outcomeEvents": config.outcome_events,
            "kpiKeys": config.kpi_keys,
            "approvals": config.approvals,
            "verification": config.verification,
            "executionAuthority": "canonical_workflow_runtime",
        },
        "created_by": actor_id,
        "updated_at": _now(),
    }
    installation = (
        client.table("play_installations")
        .upsert(
            installation_payload,
            on_conflict="org_id,environment_name,play_key",
        )
        .execute()
    )
    rows = installation.data or []
    installation_id = str(rows[0].get("id")) if rows else ""

    return {
        "entityType": "play",
        "entityId": installation_id or workflow_id,
        "playKey": platform_play.key,
        "playVersion": platform_play.version,
        "playInstallationId": installation_id or None,
        "workflowId": workflow_id,
        "workflowIds": [workflow_id],
        "workflowBinding": binding,
        "operatingMode": "OBSERVE",
        "executionAuthority": "canonical_workflow_runtime",
        "agentIds": workflow_result.get("agentIds") or [],
    }


def _install_dataset_pack(
    client: Any,
    org_id: str,
    asset: dict[str, Any],
    config: DatasetPackAssetConfig,
    *,
    actor_id: str,
    source_outcome_pack_id: str | None = None,
) -> dict[str, Any]:
    entity_id = marketplace_entity_id(
        org_id,
        str(asset["id"]),
        "dataset-pack" if source_outcome_pack_id is None else "outcome-dataset-pack",
    )
    payload = {
        "id": entity_id,
        "org_id": org_id,
        "asset_id": str(asset["id"]),
        "source_outcome_pack_id": source_outcome_pack_id,
        "status": "active",
        "config": config.model_dump(mode="json"),
        "created_by": actor_id,
        "updated_at": _now(),
    }
    client.table("marketplace_dataset_pack_installations").upsert(
        payload,
        on_conflict="id",
    ).execute()
    return {
        "entityType": "dataset_pack",
        "entityId": entity_id,
        "datasetPackId": entity_id,
        "dataset": payload["config"],
    }


def _install_dashboard_pack(
    client: Any,
    org_id: str,
    asset: dict[str, Any],
    config: DashboardPackAssetConfig,
    *,
    actor_id: str,
    source_outcome_pack_id: str | None = None,
) -> dict[str, Any]:
    entity_id = marketplace_entity_id(
        org_id,
        str(asset["id"]),
        "dashboard-pack" if source_outcome_pack_id is None else "outcome-dashboard-pack",
    )
    payload = {
        "id": entity_id,
        "org_id": org_id,
        "asset_id": str(asset["id"]),
        "source_outcome_pack_id": source_outcome_pack_id,
        "status": "active",
        "config": config.model_dump(mode="json"),
        "created_by": actor_id,
        "updated_at": _now(),
    }
    client.table("marketplace_dashboard_pack_installations").upsert(
        payload,
        on_conflict="id",
    ).execute()
    return {
        "entityType": "dashboard_pack",
        "entityId": entity_id,
        "dashboardPackId": entity_id,
        "dashboard": payload["config"],
    }


def _install_outcome_pack(
    client: Any,
    org_id: str,
    asset: dict[str, Any],
    config: OutcomePackAssetConfig,
    *,
    actor_id: str,
    environment_name: str,
    connector_ids: dict[str, str | None],
) -> dict[str, Any]:
    """Install a Marketplace 3.0 Outcome Pack as canonical Gravitre primitives."""
    root_id = marketplace_entity_id(org_id, str(asset["id"]), "outcome-pack")
    agent_ids: dict[str, str] = {}
    installed_agents: list[str] = []
    failures: list[dict[str, Any]] = []

    for index, agent_cfg in enumerate(config.agents):
        seed = agent_cfg.seed_label or f"agent-{index}"
        try:
            result = _install_ai_agent(
                client,
                org_id,
                asset,
                agent_cfg,
                actor_id=actor_id,
                environment_name=environment_name,
            )
            agent_ids[seed] = str(result["entityId"])
            installed_agents.append(str(result["entityId"]))
        except Exception as exc:  # noqa: BLE001
            failures.append({"component": "agent", "key": seed, "error": str(exc)})

    skill_package_rows: list[dict[str, Any]] = []
    capability_package_ids: list[str] = []
    requires_capability_review = False
    for skill_ref in dict.fromkeys(
        str(value).strip()
        for value in config.skill_bindings.values()
        if str(value).strip()
    ):
        try:
            result = (
                client.table("marketplace_assets")
                .select("*")
                .eq("slug", skill_ref)
                .eq("asset_type", "capability_package")
                .eq("status", "published")
                .limit(1)
                .execute()
            )
            rows = result.data or []
            if not rows:
                raise MarketplaceError(
                    f"Required skill package {skill_ref!r} is not published",
                    code="OUTCOME_PACK_SKILL_MISSING",
                )
            skill_asset = dict(rows[0])
            skill_config = CapabilityPackageAssetConfig.model_validate(
                skill_asset.get("config") or {}
            )
            installed_skill = _install_capability_package(
                client,
                org_id,
                skill_asset,
                skill_config,
                actor_id=actor_id,
                environment_name=environment_name,
            )
            package_id = str(installed_skill.get("capabilityPackageId") or installed_skill.get("entityId") or "")
            if package_id:
                capability_package_ids.append(package_id)
            requires_capability_review = (
                requires_capability_review
                or bool(installed_skill.get("requiresReview"))
            )
            skill_package_rows.append(
                {
                    "requirementRefs": [
                        requirement
                        for requirement, binding in config.skill_bindings.items()
                        if str(binding).strip() == skill_ref
                    ],
                    "marketplaceSlug": skill_ref,
                    "capabilityPackageId": package_id or None,
                    "status": installed_skill.get("status"),
                    "requiresReview": bool(installed_skill.get("requiresReview")),
                }
            )
        except Exception as exc:  # noqa: BLE001
            failures.append(
                {
                    "component": "skill_package",
                    "key": skill_ref,
                    "error": str(exc),
                }
            )

    knowledge_result = _install_knowledge_pack(
        client,
        org_id,
        asset,
        KnowledgePackAssetConfig(documents=config.knowledge),
        environment_name=environment_name,
        primary_agent_id=next(iter(installed_agents), None),
    ) if config.knowledge else {
        "entityType": "knowledge_pack",
        "entityId": root_id,
        "ragSourceIds": [],
    }

    dataset_result = _install_dataset_pack(
        client,
        org_id,
        asset,
        config.dataset,
        actor_id=actor_id,
        source_outcome_pack_id=root_id,
    )
    dashboard_result = _install_dashboard_pack(
        client,
        org_id,
        asset,
        config.dashboard,
        actor_id=actor_id,
        source_outcome_pack_id=root_id,
    )

    play_rows: list[dict[str, Any]] = []
    workflow_ids: list[str] = []
    play_installation_ids: list[str] = []
    for play_cfg in config.plays:
        try:
            result = _install_play_asset(
                client,
                org_id,
                asset,
                play_cfg,
                actor_id=actor_id,
                environment_name=environment_name,
                connector_ids=connector_ids,
                agent_ids=agent_ids,
            )
            play_rows.append({
                "playKey": result.get("playKey"),
                "playVersion": result.get("playVersion"),
                "playInstallationId": result.get("playInstallationId"),
                "workflowId": result.get("workflowId"),
                "operatingMode": result.get("operatingMode"),
            })
            if result.get("workflowId"):
                workflow_ids.append(str(result["workflowId"]))
            if result.get("playInstallationId"):
                play_installation_ids.append(str(result["playInstallationId"]))
        except Exception as exc:  # noqa: BLE001
            failures.append({"component": "play", "key": play_cfg.key, "error": str(exc)})

    # Marketplace 3.0 stays fail-closed: a partial bundle is not a
    # successful Outcome Pack install. Every required Play and agent must
    # materialize before the Marketplace install record can be written.
    if failures:
        raise MarketplaceError(
            "Outcome Pack installation could not materialize every required component",
            code="OUTCOME_PACK_COMPONENT_FAILED",
            details={"failures": failures},
        )

    return {
        "entityType": "outcome_pack",
        "entityId": root_id,
        "marketplaceVersion": config.marketplace_version,
        "agentIds": installed_agents,
        "workflowIds": workflow_ids,
        "playInstallationIds": play_installation_ids,
        "plays": play_rows,
        "ragSourceIds": knowledge_result.get("ragSourceIds") or [],
        "datasetPackId": dataset_result["datasetPackId"],
        "dashboardPackId": dashboard_result["dashboardPackId"],
        "outcomeContract": config.outcome_contract.model_dump(mode="json"),
        "kpiKeys": [row.key for row in config.outcome_contract.kpis],
        "skills": list(config.skills),
        "skillPackages": skill_package_rows,
        "capabilityPackageIds": capability_package_ids,
        "requiresCapabilityReview": requires_capability_review,
        "executionAuthority": "canonical_workflow_runtime",
    }


def _install_knowledge_pack(
    client: Any,
    org_id: str,
    asset: dict[str, Any],
    config: KnowledgePackAssetConfig,
    *,
    environment_name: str,
    primary_agent_id: str | None = None,
) -> dict[str, Any]:
    source_ids: list[str] = []
    rows: list[dict[str, Any]] = []
    for index, document in enumerate(config.documents):
        seed = document.seed_label or f"doc-{index}"
        source_id = marketplace_entity_id(org_id, str(asset["id"]), f"rag:{seed}")
        source_ids.append(source_id)
        rows.append(
            {
                "id": source_id,
                "org_id": org_id,
                "title": document.title,
                "name": document.title,
                "type": document.type,
                "status": "pending_upload",
                "environment": environment_name,
                "metadata": {**(document.metadata or {}), "marketplaceAssetId": asset["id"]},
                "agent_id": primary_agent_id,
            }
        )
    if rows:
        client.table("rag_sources").upsert(rows, on_conflict="id").execute()
    return {"entityType": "knowledge_pack", "entityId": source_ids[0], "ragSourceIds": source_ids}


def _install_department_pack(
    client: Any,
    org_id: str,
    asset: dict[str, Any],
    config: DepartmentPackAssetConfig,
    *,
    actor_id: str,
    environment_name: str,
    connector_ids: dict[str, str | None],
) -> dict[str, Any]:
    root_id = marketplace_entity_id(org_id, str(asset["id"]), "department-pack")
    agent_ids: dict[str, str] = {}
    installed_agents: list[str] = []
    failures: list[dict[str, Any]] = []

    for index, agent_cfg in enumerate(config.agents):
        seed = agent_cfg.seed_label or f"agent-{index}"
        try:
            result = _install_ai_agent(
                client,
                org_id,
                asset,
                agent_cfg,
                actor_id=actor_id,
                environment_name=environment_name,
            )
            agent_ids[seed] = result["entityId"]
            installed_agents.append(result["entityId"])
        except Exception as exc:
            failures.append({"item": seed, "error": str(exc)})

    rag_result = _install_knowledge_pack(
        client,
        org_id,
        asset,
        KnowledgePackAssetConfig(documents=config.rag_sources or []),
        environment_name=environment_name,
        primary_agent_id=next(iter(installed_agents), None),
    )
    workflow_result = _install_workflow_entity(
        client,
        org_id,
        asset,
        WorkflowAssetConfig(
            schema_version=SCHEMA_VERSION,
            name=config.workflow_name,
            description=config.workflow_description,
            steps=config.workflow_steps,
        ),
        actor_id=actor_id,
        environment_name=environment_name,
        agent_ids=agent_ids,
        connector_ids=connector_ids,
        workflow_label="department-workflow",
    )

    return {
        "entityType": "department_pack",
        "entityId": root_id,
        "agentIds": installed_agents,
        "workflowIds": [workflow_result["workflowId"]],
        "ragSourceIds": rag_result.get("ragSourceIds") or [],
        "failures": failures,
    }


def _install_connector_config(
    client: Any,
    org_id: str,
    asset: dict[str, Any],
    config: ConnectorConfigAssetConfig,
    *,
    environment_name: str,
) -> dict[str, Any]:
    connector_id = _find_active_connector_id(
        client,
        org_id,
        config.connector_type,
        environment_name=environment_name,
    )
    if config.required and not connector_id:
        raise MarketplaceError(
            f"Connector {config.connector_type} is not connected",
            code="CONNECTORS_NOT_READY",
        )
    return {
        "entityType": "connector",
        "entityId": connector_id or config.connector_type,
        "connectorId": connector_id,
        "connectorType": config.connector_type,
    }


def _install_capability_package(
    client: Any,
    org_id: str,
    asset: dict[str, Any],
    config: CapabilityPackageAssetConfig,
    *,
    actor_id: str,
    environment_name: str,
) -> dict[str, Any]:
    from app.capabilities.marketplace_install import (
        CapabilityMarketplaceInstallError,
        install_marketplace_capability_package,
    )
    from app.config import get_settings

    try:
        return install_marketplace_capability_package(
            client,
            org_id=org_id,
            actor_id=actor_id,
            asset=asset,
            config=config,
            settings=get_settings(),
            environment_name=environment_name,
        )
    except CapabilityMarketplaceInstallError as exc:
        raise MarketplaceError(
            str(exc),
            code="VALIDATION_ERROR",
            details={"capabilityPackage": True},
        ) from exc


def _install_intelligence_pack_asset(
    client: Any,
    org_id: str,
    asset: dict[str, Any],
    *,
    actor_id: str,
    install_variables: dict[str, str] | None,
    environment_name: str = "production",
    settings: Any | None = None,
) -> dict[str, Any]:
    """Wire catalog intelligence_pack installs through install_intelligence_pack (Part D P5).

    Demo packs (demo_agent_name set): create agent + workflow + connector stubs (no agentId).
    Dispatch by pack_id — Executive activates FRED; MSP activates NVD; Sales stages CRM only.
    Other packs still require installVariables.agentId.
    """
    from app.marketplace.intelligence_packs.ai_search_install import install_ai_search_pack_demo_bundle
    from app.marketplace.intelligence_packs.catalog import get_intelligence_pack_spec
    from app.marketplace.intelligence_packs.executive_install import install_executive_pack_demo_bundle
    from app.marketplace.intelligence_packs.finance_install import install_finance_pack_demo_bundle
    from app.marketplace.intelligence_packs.hr_talent_install import install_hr_talent_pack_demo_bundle
    from app.marketplace.intelligence_packs.install import install_intelligence_pack
    from app.marketplace.intelligence_packs.msp_install import install_msp_pack_demo_bundle
    from app.marketplace.intelligence_packs.cs_install import install_cs_pack_demo_bundle
    from app.marketplace.intelligence_packs.marketing_install import install_marketing_pack_demo_bundle
    from app.marketplace.intelligence_packs.platform_health_install import (
        install_platform_health_pack_demo_bundle,
    )
    from app.marketplace.intelligence_packs.prospecting_install import install_prospecting_pack_demo_bundle
    from app.marketplace.intelligence_packs.revops_install import install_revops_pack_demo_bundle
    from app.marketplace.intelligence_packs.sales_install import install_sales_pack_demo_bundle
    from app.marketplace.intelligence_packs.support_install import install_support_pack_demo_bundle

    pack_id = str(asset.get("slug") or asset.get("id") or "").strip()
    spec = get_intelligence_pack_spec(pack_id)

    if spec and spec.demo_agent_name:
        if pack_id == "msp-intelligence-pack":
            bundle = install_msp_pack_demo_bundle(
                client,
                org_id,
                asset,
                spec,
                actor_id=actor_id,
                environment_name=environment_name,
                settings=settings,
                activate_nvd=True,
            )
            return {
                "entityType": "intelligence_pack",
                "entityId": str(asset["id"]),
                "agentId": bundle.get("agentId"),
                "workflowId": bundle.get("workflowId"),
                "packId": pack_id,
                "assignmentIds": bundle.get("assignmentIds") or [],
                "assignmentCount": bundle.get("assignmentCount") or 0,
                "connectorStubs": bundle.get("connectorStubs"),
                "nvdActivated": bundle.get("nvdActivated"),
                "cisaKevActivated": bundle.get("cisaKevActivated"),
                "demoBundle": True,
            }

        if pack_id == "sales-intelligence-pack":
            bundle = install_sales_pack_demo_bundle(
                client,
                org_id,
                asset,
                spec,
                actor_id=actor_id,
                environment_name=environment_name,
                settings=settings,
            )
            return {
                "entityType": "intelligence_pack",
                "entityId": str(asset["id"]),
                "agentId": bundle.get("agentId"),
                "workflowId": bundle.get("workflowId"),
                "packId": pack_id,
                "assignmentIds": bundle.get("assignmentIds") or [],
                "assignmentCount": bundle.get("assignmentCount") or 0,
                "connectorStubs": bundle.get("connectorStubs"),
                "hubspotConnectorId": bundle.get("hubspotConnectorId"),
                "stopLinesHonored": bundle.get("stopLinesHonored"),
                "demoBundle": True,
            }

        if pack_id == "customer-success-intelligence-pack":
            bundle = install_cs_pack_demo_bundle(
                client,
                org_id,
                asset,
                spec,
                actor_id=actor_id,
                environment_name=environment_name,
                settings=settings,
            )
            return {
                "entityType": "intelligence_pack",
                "entityId": str(asset["id"]),
                "agentId": bundle.get("agentId"),
                "workflowId": bundle.get("workflowId"),
                "packId": pack_id,
                "assignmentIds": bundle.get("assignmentIds") or [],
                "assignmentCount": bundle.get("assignmentCount") or 0,
                "connectorStubs": bundle.get("connectorStubs"),
                "hubspotConnectorId": bundle.get("hubspotConnectorId"),
                "zendeskConnectorId": bundle.get("zendeskConnectorId"),
                "stopLinesHonored": bundle.get("stopLinesHonored"),
                "demoBundle": True,
            }

        if pack_id == "platform-health-intelligence-pack":
            bundle = install_platform_health_pack_demo_bundle(
                client,
                org_id,
                asset,
                spec,
                actor_id=actor_id,
                environment_name=environment_name,
                settings=settings,
            )
            return {
                "entityType": "intelligence_pack",
                "entityId": str(asset["id"]),
                "agentId": bundle.get("agentId"),
                "workflowId": bundle.get("workflowId"),
                "packId": pack_id,
                "assignmentIds": bundle.get("assignmentIds") or [],
                "assignmentCount": bundle.get("assignmentCount") or 0,
                "connectorStubs": bundle.get("connectorStubs"),
                "stopLinesHonored": bundle.get("stopLinesHonored"),
                "demoBundle": True,
            }

        if pack_id == "prospecting-intelligence-pack":
            bundle = install_prospecting_pack_demo_bundle(
                client,
                org_id,
                asset,
                spec,
                actor_id=actor_id,
                environment_name=environment_name,
                settings=settings,
            )
            return {
                "entityType": "intelligence_pack",
                "entityId": str(asset["id"]),
                "agentId": bundle.get("agentId"),
                "workflowId": bundle.get("workflowId"),
                "packId": pack_id,
                "assignmentIds": bundle.get("assignmentIds") or [],
                "assignmentCount": bundle.get("assignmentCount") or 0,
                "connectorStubs": bundle.get("connectorStubs"),
                "byoStubs": bundle.get("byoStubs"),
                "apolloConnectorId": bundle.get("apolloConnectorId"),
                "hubspotConnectorId": bundle.get("hubspotConnectorId"),
                "stopLinesHonored": bundle.get("stopLinesHonored"),
                "demoBundle": True,
            }

        if pack_id == "marketing-intelligence-pack":
            bundle = install_marketing_pack_demo_bundle(
                client,
                org_id,
                asset,
                spec,
                actor_id=actor_id,
                environment_name=environment_name,
                settings=settings,
            )
            return {
                "entityType": "intelligence_pack",
                "entityId": str(asset["id"]),
                "agentId": bundle.get("agentId"),
                "workflowId": bundle.get("workflowId"),
                "packId": pack_id,
                "assignmentIds": bundle.get("assignmentIds") or [],
                "assignmentCount": bundle.get("assignmentCount") or 0,
                "connectorStubs": bundle.get("connectorStubs"),
                "gscConnectorId": bundle.get("gscConnectorId"),
                "hubspotConnectorId": bundle.get("hubspotConnectorId"),
                "ga4ConnectorId": bundle.get("ga4ConnectorId"),
                "stopLinesHonored": bundle.get("stopLinesHonored"),
                "demoBundle": True,
            }

        if pack_id == "revops-intelligence-pack":
            bundle = install_revops_pack_demo_bundle(
                client,
                org_id,
                asset,
                spec,
                actor_id=actor_id,
                environment_name=environment_name,
                settings=settings,
            )
            return {
                "entityType": "intelligence_pack",
                "entityId": str(asset["id"]),
                "agentId": bundle.get("agentId"),
                "workflowId": bundle.get("workflowId"),
                "packId": pack_id,
                "assignmentIds": bundle.get("assignmentIds") or [],
                "assignmentCount": bundle.get("assignmentCount") or 0,
                "connectorStubs": bundle.get("connectorStubs"),
                "hubspotConnectorId": bundle.get("hubspotConnectorId"),
                "salesforceConnectorId": bundle.get("salesforceConnectorId"),
                "stopLinesHonored": bundle.get("stopLinesHonored"),
                "demoBundle": True,
            }

        if pack_id == "ai-search-intelligence-pack":
            bundle = install_ai_search_pack_demo_bundle(
                client,
                org_id,
                asset,
                spec,
                actor_id=actor_id,
                environment_name=environment_name,
                settings=settings,
            )
            return {
                "entityType": "intelligence_pack",
                "entityId": str(asset["id"]),
                "agentId": bundle.get("agentId"),
                "workflowId": bundle.get("workflowId"),
                "packId": pack_id,
                "assignmentIds": bundle.get("assignmentIds") or [],
                "assignmentCount": bundle.get("assignmentCount") or 0,
                "connectorStubs": bundle.get("connectorStubs"),
                "ahrefsConnectorId": bundle.get("ahrefsConnectorId"),
                "finseoConnectorId": bundle.get("finseoConnectorId"),
                "aiVisibilityUiConnectorId": bundle.get("aiVisibilityUiConnectorId"),
                "stopLinesHonored": bundle.get("stopLinesHonored"),
                "demoBundle": True,
            }

        if pack_id == "finance-intelligence-pack":
            bundle = install_finance_pack_demo_bundle(
                client,
                org_id,
                asset,
                spec,
                actor_id=actor_id,
                environment_name=environment_name,
                settings=settings,
            )
            return {
                "entityType": "intelligence_pack",
                "entityId": str(asset["id"]),
                "agentId": bundle.get("agentId"),
                "workflowId": bundle.get("workflowId"),
                "packId": pack_id,
                "assignmentIds": bundle.get("assignmentIds") or [],
                "assignmentCount": bundle.get("assignmentCount") or 0,
                "connectorStubs": bundle.get("connectorStubs"),
                "quickbooksConnectorId": bundle.get("quickbooksConnectorId"),
                "xeroConnectorId": bundle.get("xeroConnectorId"),
                "netsuiteConnectorId": bundle.get("netsuiteConnectorId"),
                "plaidConnectorId": bundle.get("plaidConnectorId"),
                "stopLinesHonored": bundle.get("stopLinesHonored"),
                "demoBundle": True,
            }

        if pack_id == "hr-talent-intelligence-pack":
            bundle = install_hr_talent_pack_demo_bundle(
                client,
                org_id,
                asset,
                spec,
                actor_id=actor_id,
                environment_name=environment_name,
                settings=settings,
            )
            return {
                "entityType": "intelligence_pack",
                "entityId": str(asset["id"]),
                "agentId": bundle.get("agentId"),
                "workflowId": bundle.get("workflowId"),
                "packId": pack_id,
                "assignmentIds": bundle.get("assignmentIds") or [],
                "assignmentCount": bundle.get("assignmentCount") or 0,
                "connectorStubs": bundle.get("connectorStubs"),
                "workdayConnectorId": bundle.get("workdayConnectorId"),
                "bamboohrConnectorId": bundle.get("bamboohrConnectorId"),
                "greenhouseConnectorId": bundle.get("greenhouseConnectorId"),
                "gustoConnectorId": bundle.get("gustoConnectorId"),
                "stopLinesHonored": bundle.get("stopLinesHonored"),
                "demoBundle": True,
            }

        if pack_id == "support-intelligence-pack":
            bundle = install_support_pack_demo_bundle(
                client,
                org_id,
                asset,
                spec,
                actor_id=actor_id,
                environment_name=environment_name,
                settings=settings,
            )
            return {
                "entityType": "intelligence_pack",
                "entityId": str(asset["id"]),
                "agentId": bundle.get("agentId"),
                "workflowId": bundle.get("workflowId"),
                "packId": pack_id,
                "assignmentIds": bundle.get("assignmentIds") or [],
                "assignmentCount": bundle.get("assignmentCount") or 0,
                "connectorStubs": bundle.get("connectorStubs"),
                "zendeskConnectorId": bundle.get("zendeskConnectorId"),
                "stopLinesHonored": bundle.get("stopLinesHonored"),
                "demoBundle": True,
            }

        if pack_id != "executive-intelligence-pack":
            raise MarketplaceError(
                f"Unknown intelligence pack demo installer for {pack_id}",
                code="VALIDATION_ERROR",
            )

        bundle = install_executive_pack_demo_bundle(
            client,
            org_id,
            asset,
            spec,
            actor_id=actor_id,
            environment_name=environment_name,
            settings=settings,
            activate_fred=True,
        )
        return {
            "entityType": "intelligence_pack",
            "entityId": str(asset["id"]),
            "agentId": bundle.get("agentId"),
            "workflowId": bundle.get("workflowId"),
            "packId": pack_id,
            "assignmentIds": bundle.get("assignmentIds") or [],
            "assignmentCount": bundle.get("assignmentCount") or 0,
            "connectorStubs": bundle.get("connectorStubs"),
            "fredActivated": bundle.get("fredActivated"),
            "secEdgarActivated": bundle.get("secEdgarActivated"),
            "demoBundle": True,
        }

    variables = install_variables or {}
    agent_id = str(
        variables.get("agentId")
        or variables.get("agent_id")
        or variables.get("AGENTID")
        or ""
    ).strip()
    if not agent_id:
        raise MarketplaceError(
            "intelligence_pack install requires installVariables.agentId",
            code="VALIDATION_ERROR",
        )
    result = install_intelligence_pack(
        client,
        org_id,
        agent_id,
        pack_id,
        actor_id=actor_id,
        asset_id=str(asset.get("id") or ""),
    )
    return {
        "entityType": "intelligence_pack",
        # marketplace_installs.installed_entity_id is uuid — use asset id, not slug.
        "entityId": str(asset["id"]),
        "agentId": agent_id,
        "packId": pack_id,
        "assignmentIds": [row.get("id") for row in result.get("assignments") or [] if row.get("id")],
        "assignmentCount": result.get("count") or 0,
    }


def _normalize_installed_entity_metadata(installed: dict[str, Any]) -> dict[str, Any]:
    """Ensure singular entity ids are mirrored into plural arrays for UI counts/deep links."""
    meta = {k: v for k, v in installed.items() if k not in {"entityType", "entityId"}}
    agent_ids = [str(v) for v in (meta.get("agentIds") or []) if v]
    workflow_ids = [str(v) for v in (meta.get("workflowIds") or []) if v]
    rag_ids = [str(v) for v in (meta.get("ragSourceIds") or []) if v]
    for key, bucket in (
        ("agentId", agent_ids),
        ("operatorId", agent_ids),
        ("workflowId", workflow_ids),
        ("ragSourceId", rag_ids),
    ):
        value = meta.get(key)
        if value and str(value) not in bucket:
            bucket.append(str(value))
    if agent_ids:
        meta["agentIds"] = agent_ids
    if workflow_ids:
        meta["workflowIds"] = workflow_ids
    if rag_ids:
        meta["ragSourceIds"] = rag_ids
    return meta


def _notify_asset_installed(
    client: Any,
    *,
    org_id: str,
    actor_id: str,
    asset: dict[str, Any],
    install_row: dict[str, Any],
    deep_links: list[dict[str, Any]],
) -> None:
    """Bell + email that the pack is live in this workspace."""
    title = str(asset.get("title") or asset.get("slug") or "Marketplace asset")
    primary = next((link for link in deep_links if link.get("path")), None)
    path = str((primary or {}).get("path") or "/marketplace/installed")
    body = (
        f"“{title}” is installed and ready in your Gravitre workspace. "
        "Open Agents, Workflows, or Installed to start using it."
    )
    try:
        from app.services.notification_emitter import emit_notification

        emit_notification(
            client,
            org_id=org_id,
            user_id=actor_id,
            event_type="system",
            title=f"Installed · {title}",
            body=body,
            entity_ref={
                "entity_type": "marketplace_install",
                "entity_id": str(install_row.get("id") or asset.get("id") or ""),
                "result_url": path,
            },
            channel_hints={"bell": True, "email": True},
            email_context={
                "kind": "marketplace_install",
                "asset_title": title,
                "asset_type": str(asset.get("asset_type") or ""),
                "view_path": path,
                "deep_link_count": len(deep_links),
            },
        )
    except Exception as exc:  # noqa: BLE001 — install must succeed even if notify fails
        logger.warning(
            "marketplace_install_notify_failed org_id=%s asset_id=%s error=%s",
            org_id,
            asset.get("id"),
            exc,
        )


def _record_install(
    client: Any,
    *,
    org_id: str,
    asset: dict[str, Any],
    installed: dict[str, Any],
    actor_id: str,
    install_variables: dict[str, str] | None,
    checklist: list[dict[str, Any]],
) -> dict[str, Any]:
    entity_meta = _normalize_installed_entity_metadata(installed)
    row = {
        "org_id": org_id,
        "asset_id": asset["id"],
        "asset_version": asset.get("current_version") or 1,
        "installed_entity_type": installed["entityType"],
        "installed_entity_id": installed["entityId"],
        "install_variables": install_variables or {},
        "status": "active",
        "installed_by": actor_id,
        "installed_at": _now(),
        "updated_at": _now(),
        "metadata": {
            "checklist": checklist,
            **entity_meta,
        },
    }
    existing = (
        client.table("marketplace_installs")
        .select("id")
        .eq("org_id", org_id)
        .eq("asset_id", asset["id"])
        .eq("status", "active")
        .limit(1)
        .execute()
    )
    if existing.data:
        result = (
            client.table("marketplace_installs")
            .update(row)
            .eq("id", existing.data[0]["id"])
            .execute()
        )
    else:
        result = client.table("marketplace_installs").insert(row).execute()
    return dict((result.data or [row])[0])


def _increment_install_count(client: Any, asset_id: str) -> None:
    increment_marketplace_counter(client, asset_id, "install_count")


def install_asset(
    client: Any,
    org_id: str,
    asset_id: str,
    *,
    actor_id: str,
    environment_name: str = "production",
    install_variables: dict[str, str] | None = None,
    force: bool = False,
    version_number: int | None = None,
) -> dict[str, Any]:
    """
    Install a published marketplace asset into an org via existing creation paths.

    AI agents install without connectors; connector-dependent execution stays gated.
    Non-agent assets retain their connector installation prerequisites.
    """
    asset = fetch_marketplace_asset(client, asset_id)
    _assert_asset_installable(asset)
    _assert_asset_org_scope(asset, org_id)

    from app.marketplace.entitlements import assert_install_entitlement

    assert_install_entitlement(client, org_id, asset)
    asset = _resolve_agent_install_version(client, asset, version_number)

    legacy_pack = get_pack_spec(str(asset.get("slug") or ""))
    config_payload = asset.get("config") or {}
    if (
        legacy_pack
        and asset.get("asset_type") == "department_pack"
        and config_payload == {}
    ):
        from app.services.agent_role_marketplace_service import install_department_pack

        return install_department_pack(
            client,
            org_id,
            legacy_pack.pack_id,
            actor_id=actor_id,
            environment_name=environment_name,
        )

    connector_validation = validate_connectors_for_asset(
        client,
        org_id,
        asset.get("required_connectors") or [],
        environment_name=environment_name,
        settings=None,
        probe_apollo_discovery=False,
        asset=asset,
    )
    from app.marketplace.install_ready import merge_install_ready

    ready = merge_install_ready(
        connector_can_install=bool(connector_validation["can_install"]),
        asset=asset,
    )
    if asset.get("asset_type") != "ai_agent" and not connector_validation["can_install"] and not force:
        raise MarketplaceError(
            "Connect required apps before installing this asset",
            code="CONNECTORS_NOT_READY",
            blockers=connector_validation["blockers"],
            details={"checklist": connector_validation["checklist"]},
        )
    if not ready["installReady"] and ready["installReadyErrors"] and (asset.get("asset_type") == "ai_agent" or not force):
        raise MarketplaceError(
            "This asset has broken or ambiguous workflow bindings and is not install-ready",
            code="BINDINGS_NOT_READY",
            blockers=ready["bindingBlockers"],
            details={
                "installReady": False,
                "installReadyErrors": ready["installReadyErrors"],
                "manualSetupRequired": ready["manualSetupRequired"],
            },
        )

    resolved = _resolve_asset_payload(asset, install_variables)
    try:
        parsed = parse_asset_config(str(asset["asset_type"]), resolved["config"], publish=True)
    except MarketplaceValidationError as exc:
        raise MarketplaceError(
            exc.message,
            code="VALIDATION_ERROR",
            details={"errors": exc.errors},
        ) from exc
    replacement_id = None
    if asset["asset_type"] == "ai_agent":
        replacement_id = marketplace_entity_id(org_id, str(asset["id"]), parsed.seed_label or "agent")
    _check_plan_limits(client, org_id, str(asset["asset_type"]), replacing_operator_id=replacement_id)
    connector_ids = {
        item["connectorType"]: _find_active_connector_id(
            client,
            org_id,
            item["connectorType"],
            environment_name=environment_name,
        )
        for item in connector_validation["checklist"]
        if item.get("connected")
    }

    asset_type = str(asset["asset_type"])
    if asset_type == "ai_agent":
        installed = _install_ai_agent(
            client,
            org_id,
            asset,
            parsed,  # type: ignore[arg-type]
            actor_id=actor_id,
            environment_name=environment_name,
        )
    elif asset_type == "workflow":
        installed = _install_workflow_entity(
            client,
            org_id,
            asset,
            parsed,  # type: ignore[arg-type]
            actor_id=actor_id,
            environment_name=environment_name,
            connector_ids=connector_ids,
        )
    elif asset_type == "knowledge_pack":
        installed = _install_knowledge_pack(
            client,
            org_id,
            asset,
            parsed,  # type: ignore[arg-type]
            environment_name=environment_name,
        )
    elif asset_type == "play":
        installed = _install_play_asset(
            client,
            org_id,
            asset,
            parsed,  # type: ignore[arg-type]
            actor_id=actor_id,
            environment_name=environment_name,
            connector_ids=connector_ids,
        )
    elif asset_type == "department_pack":
        installed = _install_department_pack(
            client,
            org_id,
            asset,
            parsed,  # type: ignore[arg-type]
            actor_id=actor_id,
            environment_name=environment_name,
            connector_ids=connector_ids,
        )
    elif asset_type == "dataset_pack":
        installed = _install_dataset_pack(
            client,
            org_id,
            asset,
            parsed,  # type: ignore[arg-type]
            actor_id=actor_id,
        )
    elif asset_type == "dashboard_pack":
        installed = _install_dashboard_pack(
            client,
            org_id,
            asset,
            parsed,  # type: ignore[arg-type]
            actor_id=actor_id,
        )
    elif asset_type == "outcome_pack":
        installed = _install_outcome_pack(
            client,
            org_id,
            asset,
            parsed,  # type: ignore[arg-type]
            actor_id=actor_id,
            environment_name=environment_name,
            connector_ids=connector_ids,
        )
    elif asset_type == "connector_config":
        installed = _install_connector_config(
            client,
            org_id,
            asset,
            parsed,  # type: ignore[arg-type]
            environment_name=environment_name,
        )
    elif asset_type == "capability_package":
        installed = _install_capability_package(
            client,
            org_id,
            asset,
            parsed,  # type: ignore[arg-type]
            actor_id=actor_id,
            environment_name=environment_name,
        )
    elif asset_type == "intelligence_pack":
        from app.config import get_settings

        installed = _install_intelligence_pack_asset(
            client,
            org_id,
            asset,
            actor_id=actor_id,
            install_variables=install_variables,
            environment_name=environment_name,
            settings=get_settings(),
        )
    else:
        raise MarketplaceError(f"Unsupported asset type: {asset_type}", code="VALIDATION_ERROR")

    install_row = _record_install(
        client,
        org_id=org_id,
        asset=asset,
        installed=installed,
        actor_id=actor_id,
        install_variables=install_variables,
        checklist=connector_validation["checklist"],
    )
    _increment_install_count(client, str(asset["id"]))

    write_audit_event(
        client,
        org_id=org_id,
        actor_id=actor_id,
        action=AUDIT_ASSET_INSTALLED,
        resource_type=RESOURCE_TYPE_MARKETPLACE_ASSET,
        resource_id=str(asset["id"]),
        metadata={
            "assetType": asset_type,
            "slug": asset.get("slug"),
            "entityType": installed["entityType"],
            "entityId": installed["entityId"],
            "installId": install_row.get("id"),
            "assetVersion": asset.get("current_version") or 1,
        },
    )
    from app.marketplace.support import build_install_deep_links

    deep_links = build_install_deep_links(install_row)
    _notify_asset_installed(
        client,
        org_id=org_id,
        actor_id=actor_id,
        asset=asset,
        install_row=install_row,
        deep_links=deep_links,
    )
    logger.info(
        "marketplace_asset_installed org_id=%s asset_id=%s entity_type=%s entity_id=%s",
        org_id,
        asset_id,
        installed["entityType"],
        installed["entityId"],
    )
    return {
        "installed": True,
        "assetId": asset_id,
        "assetType": asset_type,
        "slug": asset.get("slug"),
        "title": asset.get("title"),
        "install": install_row,
        "entities": installed,
        "deepLinks": deep_links,
        "connectorChecklist": connector_validation["checklist"],
        **({"connectorProfile": connector_validation["connectorProfile"]} if "connectorProfile" in connector_validation else {}),
    }


def preview_install(
    client: Any,
    org_id: str,
    asset_id: str,
    *,
    environment_name: str = "production",
    settings: Any | None = None,
) -> dict[str, Any]:
    asset = fetch_marketplace_asset(client, asset_id)
    _assert_asset_org_scope(asset, org_id)
    _assert_enrichment_snapshot_published(client, asset)
    if settings is None:
        try:
            from app.config import get_settings

            settings = get_settings()
        except Exception:  # noqa: BLE001
            settings = None
    validation = validate_connectors_for_asset(
        client,
        org_id,
        asset.get("required_connectors") or [],
        environment_name=environment_name,
        settings=settings,
        probe_apollo_discovery=True,
        asset=asset,
    )
    from app.marketplace.entitlements import get_entitlement_status
    from app.marketplace.install_ready import merge_install_ready

    entitlement = get_entitlement_status(client, org_id, asset)
    payment_blockers: list[dict[str, Any]] = []
    entitlement_ok = not entitlement["requiresPayment"] or entitlement["hasEntitlement"]
    ready = merge_install_ready(
        connector_can_install=bool(validation["can_install"]),
        asset=asset,
        entitlement_blocks=not entitlement_ok,
    )
    can_install = bool(ready["installReady"])
    if entitlement["requiresPayment"] and not entitlement["hasEntitlement"]:
        payment_blockers.append(
            {
                "connector": "payment",
                "reason": "Purchase required before install",
                "action_url": f"/marketplace/assets/{asset.get('slug')}?purchase=1",
            }
        )
    # Public Marketplace distribution never substitutes for the destination
    # organization's capability activation decision. Every portable capability
    # enters quarantine after install, regardless of publisher/risk metadata.
    capability_requires_review = str(asset.get("asset_type") or "") == "capability_package"

    return {
        "assetId": asset_id,
        "slug": asset.get("slug"),
        "assetType": asset.get("asset_type"),
        "canInstall": can_install,
        "installReady": ready["installReady"],
        "requiresReviewAfterInstall": capability_requires_review,
        "installReadyErrors": ready["installReadyErrors"],
        "manualSetupRequired": ready["manualSetupRequired"],
        "blockers": ([] if asset.get("asset_type") == "ai_agent" else validation["blockers"]) + payment_blockers + ready["bindingBlockers"],
        "capabilityBlockers": validation["blockers"],
        "connectorChecklist": validation["checklist"],
        **({"connectorProfile": validation["connectorProfile"]} if "connectorProfile" in validation else {}),
        **entitlement,
    }
