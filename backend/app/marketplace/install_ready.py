"""Install-ready evaluation: connectors + design-time bindings + honesty labels."""
from __future__ import annotations

from typing import Any

from app.workflows.binding_validation import validate_bindings
from app.workflows.constants import SCHEMA_VERSION

# Connectors without completed-work honesty audit (STA-337). Packs that require
# these get an explicit manualSetupRequired label — never a silent fail.
# Cleared 2026-08-04 after live PASS: microsoft365/outlook, google_ads, google_analytics.
HONESTY_GATED_CONNECTORS: dict[str, str] = {}


def _extract_workflow_steps(asset: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    config = asset.get("config") if isinstance(asset.get("config"), dict) else {}
    asset_type = str(asset.get("asset_type") or "")
    if asset_type == "workflow" and isinstance(config.get("steps"), list):
        return list(config["steps"]), str(config.get("schema_version") or SCHEMA_VERSION)
    if asset_type == "department_pack" and isinstance(config.get("workflow_steps"), list):
        return list(config["workflow_steps"]), SCHEMA_VERSION
    # Intelligence packs may embed demo workflow steps under config.workflowSteps / workflow_steps.
    for key in ("workflow_steps", "workflowSteps", "steps"):
        if isinstance(config.get(key), list) and config[key]:
            return list(config[key]), str(config.get("schema_version") or SCHEMA_VERSION)
    return [], SCHEMA_VERSION


def _declared_install_keys(asset: dict[str, Any]) -> set[str]:
    raw = asset.get("install_variables")
    keys: set[str] = set()
    if isinstance(raw, list):
        for row in raw:
            if isinstance(row, dict) and row.get("key"):
                keys.add(str(row["key"]))
            elif hasattr(row, "key"):
                keys.add(str(row.key))
    # A Play's runtime inputs ($TICKET_ID, ...) are supplied per run, not at install.
    # Publish validation (schemas.py) already declares them; mirror that here so a
    # published Play is not refused at install for the same bindings.
    config = asset.get("config") if isinstance(asset.get("config"), dict) else {}
    if str(asset.get("asset_type") or "") == "play":
        keys.update(
            str(value).strip() for value in (config.get("runtime_inputs") or []) if str(value).strip()
        )
    return keys


def installed_workflow_declared_inputs(client: Any, org_id: str, workflow_def: dict[str, Any] | None) -> set[str] | None:
    """The declared set a canvas save of a Marketplace-installed workflow validates with.

    It is the set install validated with (``_declared_install_keys``), taken only
    from the server: the workflow's install-written ``marketplaceAssetId`` (no
    workflow route lets a user set ``workflow_defs.config``) and an active
    ``marketplace_installs`` row for this org and asset. Anything else returns
    None, so the save refuses ``$NAME`` bindings exactly as before.
    """
    raw = workflow_def.get("config") if isinstance(workflow_def, dict) else None
    config = raw if isinstance(raw, dict) else {}
    asset_id = str(config.get("marketplaceAssetId") or "").strip()
    if not asset_id or not org_id:
        return None
    try:
        installed = (
            client.table("marketplace_installs")
            .select("id")
            .eq("org_id", org_id)
            .eq("asset_id", asset_id)
            .eq("status", "active")
            .limit(1)
            .execute()
        )
        if not (installed.data or []):
            return None
        from app.marketplace.service import fetch_marketplace_asset

        asset = fetch_marketplace_asset(client, asset_id)
    except Exception:  # noqa: BLE001 - unknown install state declares nothing (fail closed)
        return None
    if str(asset.get("id") or "") != asset_id:
        return None
    return _declared_install_keys(asset) or None


def _manual_setup_required(required_connectors: list[Any]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for row in required_connectors or []:
        if isinstance(row, dict):
            ctype = str(row.get("connectorType") or row.get("connector_type") or "").strip().lower()
            required = bool(row.get("required", True))
        else:
            ctype = str(getattr(row, "connector_type", "") or "").strip().lower()
            required = bool(getattr(row, "required", True))
        if not required or not ctype:
            continue
        note = HONESTY_GATED_CONNECTORS.get(ctype)
        if note:
            out.append({"connector": ctype, "reason": note})
    return out


def evaluate_binding_install_ready(asset: dict[str, Any]) -> dict[str, Any]:
    """Run Part 1 binding validation for an asset's embedded workflow (if any)."""
    steps, schema_version = _extract_workflow_steps(asset)
    if not steps:
        return {
            "installReady": True,
            "installReadyErrors": [],
            "hasWorkflowBindings": False,
        }
    result = validate_bindings(
        {"schema_version": schema_version, "steps": steps},
        declared_parameters=_declared_install_keys(asset),
    )
    errors = [e.as_dict() for e in result.errors]
    return {
        "installReady": result.ok,
        "installReadyErrors": errors,
        "hasWorkflowBindings": True,
    }


def merge_install_ready(
    *,
    connector_can_install: bool,
    asset: dict[str, Any],
    entitlement_blocks: bool = False,
) -> dict[str, Any]:
    """Combine connector checklist, binding gate, and honesty labels."""
    binding = evaluate_binding_install_ready(asset)
    manual = _manual_setup_required(asset.get("required_connectors") or [])
    connector_eligible = connector_can_install or asset.get("asset_type") == "ai_agent"
    install_ready = bool(connector_eligible and binding["installReady"] and not entitlement_blocks)
    blockers: list[dict[str, Any]] = []
    for err in binding["installReadyErrors"]:
        blockers.append(
            {
                "connector": "workflow_bindings",
                "reason": err.get("message") or err.get("code"),
                "code": err.get("code"),
                "stepId": err.get("stepId"),
                "action_url": None,
            }
        )
    return {
        "installReady": install_ready,
        "installReadyErrors": binding["installReadyErrors"],
        "hasWorkflowBindings": binding["hasWorkflowBindings"],
        "manualSetupRequired": manual,
        "bindingBlockers": blockers,
    }
