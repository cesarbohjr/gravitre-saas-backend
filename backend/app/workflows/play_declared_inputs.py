"""Per-run inputs a canvas save may bind for a Play-bound workflow.

An installed Play's steps bind its published runtime inputs (``$TICKET_ID``,
``$TARGET_STATUS``). Install validation and Marketplace materialization accept
exactly that set; without it, re-saving the installed workflow's unchanged canvas
fails with ``binding.dollar_unresolved``.

The set comes only from stored server state, never from the save request:

* the workflow's ``workflow_defs.config`` carries a Play binding (where
  ``bind_play_to_workflow`` writes it) and the ``marketplaceAssetId`` it was
  installed from;
* that asset is a Play whose ``config.key`` is the bound Play.

Anything else (no binding, no asset, another asset type, a different Play)
declares nothing, so the save keeps the default rule: any ``$NAME`` is refused.
Install variables are not included; they are resolved at install time.
"""
from __future__ import annotations

from typing import Any
from uuid import UUID

from app.plays.workflow_bindings import play_binding_for_workflow


def _uuid(value: Any) -> str | None:
    try:
        return str(UUID(str(value)))
    except (TypeError, ValueError):
        return None


def bound_play_runtime_inputs(client: Any, org_id: str, workflow_id: str) -> set[str] | None:
    rows = (
        client.table("workflow_defs").select("id, config").eq("org_id", org_id)
        .eq("id", workflow_id).limit(1).execute().data
        or []
    )
    if not rows:
        return None
    binding = play_binding_for_workflow(rows[0])
    config = rows[0].get("config") if isinstance(rows[0].get("config"), dict) else {}
    asset_id = _uuid(config.get("marketplaceAssetId"))
    if binding is None or asset_id is None:
        return None
    assets = (
        client.table("marketplace_assets").select("id, asset_type, config")
        .eq("id", asset_id).limit(1).execute().data
        or []
    )
    asset = assets[0] if assets else {}
    asset_config = asset.get("config") if isinstance(asset.get("config"), dict) else {}
    if str(asset.get("asset_type") or "") != "play":
        return None
    if str(asset_config.get("key") or "").strip().lower() != str(binding.get("key") or "").strip().lower():
        return None
    declared = {str(v).strip() for v in asset_config.get("runtime_inputs") or () if str(v).strip()}
    return declared or None
