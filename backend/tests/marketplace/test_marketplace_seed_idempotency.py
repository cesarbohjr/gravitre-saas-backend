"""MKT-AUDIT-4.5: Seed script idempotency."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

from app.marketplace.seed_catalog import list_catalog_assets
from app.marketplace.schemas import validate_asset_payload
from app.marketplace.seed_service import upsert_catalog_asset


@patch("app.marketplace.seed_service.fetch_publisher_id", return_value="pub-1")
def test_rerunning_seed_does_not_duplicate_assets(mock_publisher):
    # This contract covers ordinary unversioned seed refresh. Marketing Analyst
    # now uses the approved versioned enrichment path, tested with real filters
    # in test_paid_media.py. Select an unchanged asset explicitly.
    asset = next(a for a in list_catalog_assets() if a.slug == "product-icp-strategist")
    table = MagicMock()
    table.select.return_value = table
    table.eq.return_value = table
    table.limit.return_value = table
    table.insert.return_value = table
    table.update.return_value = table
    table.upsert.return_value = table
    validated = validate_asset_payload(
        asset_type=asset.asset_type, config=asset.config, install_variables=asset.install_variables,
        required_connectors=asset.required_connectors, publish=True,
    )
    # The second run finds what the first run stored (versioned fields unchanged).
    stored = {"id": "asset-1", "current_version": 1, "config": validated["config"],
              "required_connectors": validated["required_connectors"], "required_permissions": [],
              "install_variables": validated["install_variables"]}
    table.execute.side_effect = [
        MagicMock(data=[]),
        MagicMock(data=[{"id": "asset-1", "current_version": 1}]),
        MagicMock(data=[]),
        MagicMock(data=[stored]),
        MagicMock(data=[{"id": "asset-1", "current_version": 1}]),
        MagicMock(data=[{"id": "asset-1", "current_version": 1}]),
        MagicMock(data=[]),
    ]
    client = MagicMock()
    client.table.return_value = table

    upsert_catalog_asset(client, "pub-1", asset)
    upsert_catalog_asset(client, "pub-1", asset)

    assert table.insert.call_count == 1
    assert table.update.call_count == 1
