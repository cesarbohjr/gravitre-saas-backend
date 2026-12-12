"""Per-run inputs a canvas save may bind for a Play-bound workflow.

An installed Play's steps bind its published runtime inputs (``$TICKET_ID``,
``$TARGET_STATUS``). Install validation and Marketplace materialization accept
exactly that set; without it, re-saving the installed workflow's unchanged canvas
fails with ``binding.dollar_unresolved``.

The set comes only from stored server state, never from the save request:

* the workflow's ``workflow_defs.config`` carries a Play binding (where
  ``bind_play_to_workflow`` writes it) and the ``marketplaceAssetId`` it was
  installed from;
* that asset is a Play;
* the org's active ``marketplace_installs`` row for that asset names this workflow
  (``metadata.workflowId`` / ``workflowIds``) and records the ``asset_version`` the
  install materialized;
* that version's ``marketplace_asset_versions`` snapshot is the bound Play
  (``config.key``), and its ``config.runtime_inputs`` is the declared set.

The **installed** version governs, not the listing's ``current_version``: a
publisher can revise a listing under the same asset id after install (publish
bumps ``current_version`` and snapshots the new config), and the installed graph
was validated against the version it was installed from. Reinstalling moves the
install row (and the deterministic workflow id's graph) to the new version.

Anything else (no binding, no install of this workflow, more than one recorded
version, a missing snapshot, another asset type, a different Play) declares
nothing, so the save keeps the default rule: any ``$NAME`` is refused. Install
variables are not included; they are resolved at install time.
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


def _key(value: Any) -> str:
    return str(value or "").strip().lower()


def _install_names_workflow(row: dict[str, Any], workflow_id: str) -> bool:
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    named = {str(v) for v in (meta.get("workflowIds") or []) if v}
    if meta.get("workflowId"):
        named.add(str(meta["workflowId"]))
    return workflow_id in named


def _installed_version(client: Any, org_id: str, asset_id: str, workflow_id: str) -> int | None:
    rows = (
        client.table("marketplace_installs").select("asset_version, metadata, status")
        .eq("org_id", org_id).eq("asset_id", asset_id).eq("status", "active").execute().data
        or []
    )
    versions: set[int] = set()
    for row in rows:
        if str(row.get("status") or "") != "active" or not _install_names_workflow(row, workflow_id):
            continue
        try:
            versions.add(int(row.get("asset_version")))
        except (TypeError, ValueError):
            return None
    return versions.pop() if len(versions) == 1 else None


def bound_play_runtime_inputs(client: Any, org_id: str, workflow_id: str) -> set[str] | None:
    workflow_id = _uuid(workflow_id) or ""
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
        client.table("marketplace_assets").select("id, asset_type")
        .eq("id", asset_id).limit(1).execute().data
        or []
    )
    if not assets or str(assets[0].get("asset_type") or "") != "play":
        return None
    version = _installed_version(client, org_id, asset_id, workflow_id)
    if version is None:
        return None
    snapshots = (
        client.table("marketplace_asset_versions").select("config")
        .eq("asset_id", asset_id).eq("version_number", version).limit(1).execute().data
        or []
    )
    snapshot = snapshots[0].get("config") if snapshots and isinstance(snapshots[0].get("config"), dict) else {}
    if not snapshot or _key(snapshot.get("key")) != _key(binding.get("key")):
        return None
    declared = {str(v).strip() for v in snapshot.get("runtime_inputs") or () if str(v).strip()}
    return declared or None
