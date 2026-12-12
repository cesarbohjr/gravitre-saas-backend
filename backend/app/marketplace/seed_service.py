"""Persist Gravitre marketplace starter catalog to Supabase (MKT-4.1 – MKT-4.5)."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from app.marketplace.schemas import validate_asset_payload
from app.marketplace.seed_catalog import LEGACY_PACK_SLUG_MAP, CatalogAsset, list_catalog_assets
from app.services.department_pack_catalog import pack_seed_id

logger = logging.getLogger(__name__)

_VERSIONED_FIELDS = ("config", "required_connectors", "required_permissions", "install_variables")


def _update_approved_enrichment(
    client: Any, existing: dict[str, Any], row: dict[str, Any], *, slug: str,
) -> dict[str, Any]:
    """Version the approved tranche without overwriting its baseline snapshot.

    Insert snapshots before advancing the live pointer. A concurrent update
    fails closed; a pending snapshot can remain inert and is never installed.
    No other catalog seeding behavior changes in this checkpoint.
    """
    if existing.get("org_id") or existing.get("publisher_id") != row["publisher_id"]:
        raise PermissionError("Approved catalog enrichment cannot replace another publisher or tenant asset")
    if all(existing.get(key) == row[key] for key in _VERSIONED_FIELDS):
        # Resume an interrupted final publication without minting another
        # version or claiming that an unrelated/missing snapshot was released.
        snapshots = (
            client.table("marketplace_asset_versions").select("*")
            .eq("asset_id", existing["id"]).eq("version_number", int(existing.get("current_version") or 1))
            .limit(1).execute()
        ).data
        if not snapshots or any(snapshots[0].get(key) != row[key] for key in _VERSIONED_FIELDS):
            raise RuntimeError("Active enrichment snapshot is missing or inconsistent")
        if not snapshots[0].get("published_at"):
            client.table("marketplace_asset_versions").update({"published_at": row["published_at"]}).eq(
                "asset_id", existing["id"],
            ).eq("version_number", int(existing.get("current_version") or 1)).execute()
        return {"id": str(existing["id"]), "slug": slug}
    if not isinstance(existing.get("config"), dict):
        raise ValueError("Cannot version enrichment without the prior asset config")
    asset_id = str(existing["id"])
    current = int(existing.get("current_version") or 1)
    baseline = {
        "asset_id": asset_id, "version_number": current,
        **{key: existing.get(key) or ({} if key == "config" else []) for key in _VERSIONED_FIELDS},
        "change_summary": "Snapshot before approved Agency Agents enrichment",
        "published_at": existing.get("published_at") or row["published_at"],
    }
    client.table("marketplace_asset_versions").upsert(
        baseline, on_conflict="asset_id,version_number", ignore_duplicates=True,
    ).execute()
    latest = (
        client.table("marketplace_asset_versions").select("version_number")
        .eq("asset_id", asset_id).order("version_number", desc=True).limit(1).execute()
    )
    next_version = max(current, int((latest.data or [{"version_number": current}])[0]["version_number"])) + 1
    client.table("marketplace_asset_versions").insert({
        "asset_id": asset_id, "version_number": next_version,
        **{key: row[key] for key in _VERSIONED_FIELDS},
        "change_summary": "PR581 approved existing-agent enrichment",
        "published_at": None,
    }).execute()
    updated = (
        client.table("marketplace_assets").update({**row, "current_version": next_version})
        .eq("id", asset_id).eq("current_version", current).execute()
    )
    if not updated.data:
        raise RuntimeError("Catalog asset changed during enrichment; retry from its current version")
    client.table("marketplace_asset_versions").update({"published_at": row["published_at"]}).eq(
        "asset_id", asset_id,
    ).eq("version_number", next_version).execute()
    return {"id": asset_id, "slug": slug}


class CatalogVersionChangeRequired(RuntimeError):
    """The ordinary seed refused to redefine an existing catalog asset version in place."""

    def __init__(self, slug: str, fields: tuple[str, ...], current_version: int) -> None:
        self.slug, self.fields, self.current_version = slug, fields, current_version
        super().__init__(
            f"Catalog asset {slug!r} changed {', '.join(fields)} at version {current_version}; "
            "the ordinary seed does not redefine an existing version. Publish a new version "
            "through the versioned publish or approved enrichment path."
        )


def _versioned_value(key: str, value: Any) -> Any:
    return value if value is not None else ({} if key == "config" else [])


def _changed_versioned_fields(existing: dict[str, Any], row: dict[str, Any]) -> tuple[str, ...]:
    return tuple(
        key for key in _VERSIONED_FIELDS
        if _versioned_value(key, existing.get(key)) != _versioned_value(key, row.get(key))
    )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _is_missing_table_error(error: Exception) -> bool:
    message = str(error).lower()
    return "does not exist" in message or ("relation" in message and "does not exist" in message)


def fetch_publisher_id(client: Any, *, slug: str = "gravitre") -> str:
    result = (
        client.table("marketplace_publishers")
        .select("id")
        .eq("slug", slug)
        .limit(1)
        .execute()
    )
    if not result.data:
        raise RuntimeError(f"Marketplace publisher not found: {slug!r}")
    return str(result.data[0]["id"])


def _asset_row(publisher_id: str, asset: CatalogAsset, *, validated: dict[str, Any]) -> dict[str, Any]:
    now = _now()
    return {
        "publisher_id": publisher_id,
        "org_id": None,
        "slug": asset.slug,
        "title": asset.title,
        "description": asset.description,
        "asset_type": asset.asset_type,
        "category": asset.category,
        "department": asset.department,
        "tags": asset.tags,
        "visibility": "public",
        "status": "published",
        "pricing_type": asset.pricing_type,
        "price_cents": asset.price_cents,
        "pack_tier": asset.pack_tier,
        "currency": "usd",
        "config": validated["config"],
        "required_connectors": validated["required_connectors"],
        "required_permissions": [],
        "install_variables": validated["install_variables"],
        "current_version": 1,
        "published_at": now,
        "updated_at": now,
        "business_outcome": asset.business_outcome,
        "use_case": asset.use_case,
        "estimated_hours_saved": asset.estimated_hours_saved,
    }


def upsert_catalog_asset(
    client: Any,
    publisher_id: str,
    asset: CatalogAsset,
    *,
    disposable_play_preview: bool = False,
) -> dict[str, Any]:
    from app.marketplace.marketplace3.outcome_pack_plays import is_pending_release_play

    if is_pending_release_play(asset.slug):
        from urllib.parse import urlsplit

        endpoint = urlsplit(str(getattr(client, "supabase_url", "")))
        if not (
            disposable_play_preview
            and endpoint.scheme == "http"
            and endpoint.hostname == "127.0.0.1"
            and endpoint.port == 54321
            and not endpoint.username and not endpoint.password
        ):
            raise PermissionError("Growth/Sales Play listings are not approved for public seeding")

    # Review previews use the install schema but are never publication-ready.
    # Fail before any DB access if a caller accidentally feeds them to seeding.
    metadata = asset.config.get("config")
    if isinstance(metadata, dict) and metadata.get("source") == "agency_agents":
        raise PermissionError("Agency Agents packages require explicit product approval before seeding")
    validated = validate_asset_payload(
        asset_type=asset.asset_type,
        config=asset.config,
        install_variables=asset.install_variables,
        required_connectors=asset.required_connectors,
        publish=True,
    )
    row = _asset_row(publisher_id, asset, validated=validated)
    existing = (
        client.table("marketplace_assets")
        .select("*")
        .eq("slug", asset.slug)
        .limit(1)
        .execute()
    )
    if existing.data:
        from app.capabilities.agency_enrichment import enrichment_for_slug

        from app.capabilities.paid_media import role_for_slug

        from app.capabilities.operations_roles import role_for_slug as operations_role_for_slug

        from app.capabilities.software_roles import role_for_slug as software_role_for_slug

        if enrichment_for_slug(asset.slug) is not None or role_for_slug(asset.slug) is not None or operations_role_for_slug(asset.slug) is not None or software_role_for_slug(asset.slug) is not None:
            return _update_approved_enrichment(client, existing.data[0], row, slug=asset.slug)
        current = existing.data[0]
        changed = _changed_versioned_fields(current, row)
        if changed:
            # An installed org keeps the version it installed; the ordinary seed
            # must not redefine it in place. Revisions go through a versioned path.
            raise CatalogVersionChangeRequired(
                asset.slug, changed, int(current.get("current_version") or 1),
            )
        asset_id = str(current["id"])
        version_number = max(1, int(current.get("current_version") or 1))
        client.table("marketplace_assets").update(
            {**row, "current_version": version_number},
        ).eq("id", asset_id).execute()
        # Unchanged content: create the current snapshot if it is missing, never rewrite one.
        snapshot_conflict = {"on_conflict": "asset_id,version_number", "ignore_duplicates": True}
    else:
        inserted = client.table("marketplace_assets").insert(row).execute()
        asset_id = str((inserted.data or [row])[0]["id"])
        version_number = 1
        snapshot_conflict = {"on_conflict": "asset_id,version_number"}

    version_row = {
        "asset_id": asset_id,
        "version_number": version_number,
        "config": validated["config"],
        "required_connectors": validated["required_connectors"],
        "required_permissions": [],
        "install_variables": validated["install_variables"],
        "change_summary": "Starter catalog seed",
        "published_at": row["published_at"],
    }
    client.table("marketplace_asset_versions").upsert(version_row, **snapshot_conflict).execute()
    return {"id": asset_id, "slug": asset.slug}


def sync_pack_items(client: Any, pack: CatalogAsset, slug_to_id: dict[str, str]) -> int:
    if not pack.pack_children:
        return 0
    pack_id = slug_to_id.get(pack.slug)
    if not pack_id:
        raise RuntimeError(f"pack asset missing after upsert: {pack.slug}")
    client.table("marketplace_pack_items").delete().eq("pack_asset_id", pack_id).execute()
    rows: list[dict[str, Any]] = []
    for index, child_slug in enumerate(pack.pack_children):
        child_id = slug_to_id.get(child_slug)
        if not child_id:
            raise RuntimeError(f"pack {pack.slug} references unknown child slug: {child_slug}")
        rows.append(
            {
                "pack_asset_id": pack_id,
                "child_asset_id": child_id,
                "sort_order": index,
                "required": True,
            }
        )
    if rows:
        client.table("marketplace_pack_items").insert(rows).execute()
    return len(rows)


def validate_catalog_assets(assets: list[CatalogAsset] | None = None) -> dict[str, Any]:
    catalog = assets or list_catalog_assets()
    for asset in catalog:
        validate_asset_payload(
            asset_type=asset.asset_type,
            config=asset.config,
            install_variables=asset.install_variables,
            required_connectors=asset.required_connectors,
            publish=True,
        )
    pack_item_count = sum(
        len(asset.pack_children)
        for asset in catalog
        if asset.asset_type in {"department_pack", "outcome_pack"}
    )
    return {
        "asset_count": len(catalog),
        "pack_item_count": pack_item_count,
    }


def seed_marketplace_catalog(
    client: Any,
    *,
    publisher_slug: str = "gravitre",
    dry_run: bool = False,
) -> dict[str, Any]:
    from app.marketplace.marketplace3.outcome_pack_plays import is_pending_release_play

    # Keep draft release candidates in the source inventory but out of the
    # write loop entirely, even when a previous slug/version exists.
    assets = [asset for asset in list_catalog_assets() if not is_pending_release_play(asset.slug)]
    if dry_run:
        summary = validate_catalog_assets(assets)
        return {"dry_run": True, **summary}

    publisher_id = fetch_publisher_id(client, slug=publisher_slug)
    slug_to_id: dict[str, str] = {}
    for asset in assets:
        saved = upsert_catalog_asset(client, publisher_id, asset)
        slug_to_id[saved["slug"]] = saved["id"]

    pack_items = 0
    for asset in assets:
        if asset.asset_type in {"department_pack", "outcome_pack"}:
            pack_items += sync_pack_items(client, asset, slug_to_id)

    return {
        "publisher_id": publisher_id,
        "asset_count": len(slug_to_id),
        "pack_item_count": pack_items,
        "slugs": sorted(slug_to_id),
    }


def _legacy_installed_entity_id(org_id: str, pack_id: str, row: dict[str, Any]) -> str:
    workflow_ids = row.get("workflow_ids") or []
    if isinstance(workflow_ids, list) and workflow_ids:
        return str(workflow_ids[0])
    return pack_seed_id(org_id, f"{pack_id}:workflow")


def backfill_legacy_department_pack_installs(client: Any, slug_to_id: dict[str, str]) -> dict[str, Any]:
    """MKT-4.5: copy org_department_pack_installs rows into marketplace_installs."""
    try:
        legacy = client.table("org_department_pack_installs").select("*").execute()
    except Exception as exc:
        if _is_missing_table_error(exc):
            return {"backfilled": 0, "skipped": 0, "reason": "legacy_table_missing"}
        raise

    backfilled = 0
    skipped = 0
    for row in legacy.data or []:
        pack_id = str(row.get("pack_id") or "")
        org_id = str(row.get("org_id") or "")
        if not pack_id or not org_id:
            skipped += 1
            continue
        asset_slug = LEGACY_PACK_SLUG_MAP.get(pack_id, pack_id)
        asset_id = slug_to_id.get(asset_slug)
        if not asset_id:
            logger.warning("backfill_skip_unknown_pack pack_id=%s mapped_slug=%s", pack_id, asset_slug)
            skipped += 1
            continue

        entity_id = _legacy_installed_entity_id(org_id, pack_id, row)
        install_row = {
            "org_id": org_id,
            "asset_id": asset_id,
            "asset_version": 1,
            "installed_entity_type": "department_pack",
            "installed_entity_id": entity_id,
            "install_variables": {},
            "status": "active",
            "installed_by": row.get("installed_by"),
            "installed_at": row.get("installed_at") or _now(),
            "updated_at": row.get("updated_at") or _now(),
            "metadata": {
                "backfilledFrom": "org_department_pack_installs",
                "legacyPackId": pack_id,
                "agentIds": row.get("agent_ids") or [],
                "workflowIds": row.get("workflow_ids") or [],
                "ragSourceIds": row.get("rag_source_ids") or [],
                "checklist": row.get("connector_checklist") or [],
            },
        }
        existing = (
            client.table("marketplace_installs")
            .select("id")
            .eq("org_id", org_id)
            .eq("asset_id", asset_id)
            .eq("status", "active")
            .limit(1)
            .execute()
        )
        if existing.data:
            client.table("marketplace_installs").update(install_row).eq("id", existing.data[0]["id"]).execute()
        else:
            client.table("marketplace_installs").insert(install_row).execute()
        backfilled += 1

    return {"backfilled": backfilled, "skipped": skipped}
