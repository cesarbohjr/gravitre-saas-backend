"""CRM Plays must be installable through the canonical catalog, not fixture-only rows."""
from app.marketplace.seed_catalog import list_catalog_assets
from app.outcome_packs import registry


def test_catalog_registers_signed_in_crm_journey_plays_without_certifying_packs():
    assets = list_catalog_assets()
    slugs = [a.slug for a in assets]
    assert len(slugs) == len(set(slugs))

    for key in ("meeting-to-opportunity", "pipeline-progression", "deal-risk-review", "forecast-hygiene",
                "meeting-next-step-coach", "stalled-deal-recovery"):
        matches = [a for a in assets if a.asset_type == "play" and
                   a.slug in (f"growth-pipeline-play-{key}", f"sales-pipeline-play-{key}")]
        assert len(matches) == 1, key
        found = matches[0]
        pack = registry.get_pack(found.slug.split("-play-", 1)[0])
        assert found.config == next(play for play in pack.raw_config["plays"] if play["key"] == key)
        assert not getattr(found, "certified", False)


def test_unreleased_plays_are_not_written_or_reseeded_by_the_generic_runner(monkeypatch):
    from types import SimpleNamespace
    from app.marketplace import seed_service

    assets = list_catalog_assets()
    preview = next(a for a in assets if a.slug == "growth-pipeline-play-meeting-to-opportunity")
    legacy = next(a for a in assets if a.asset_type == "workflow")
    monkeypatch.setattr(seed_service, "list_catalog_assets", lambda: [legacy, preview])
    monkeypatch.setattr(seed_service, "fetch_publisher_id", lambda *_a, **_k: "publisher")
    seeded = []

    def write(_client, _publisher, asset):
        seeded.append(asset.slug)
        return {"slug": asset.slug, "id": "legacy-id"}

    monkeypatch.setattr(seed_service, "upsert_catalog_asset", write)
    client = SimpleNamespace(supabase_url="https://example.invalid")
    for _ in range(2):
        assert seed_service.seed_marketplace_catalog(client)["slugs"] == [legacy.slug]
    assert seeded == [legacy.slug, legacy.slug]


def test_direct_seed_requires_explicit_local_disposable_preview():
    from types import SimpleNamespace

    import pytest

    from app.marketplace.seed_service import upsert_catalog_asset

    asset = next(a for a in list_catalog_assets() if a.slug == "growth-pipeline-play-meeting-to-opportunity")
    for endpoint, opt_in in (("http://127.0.0.1:54321", False), ("https://example.invalid", True),
                             ("http://127.0.0.1:443", True)):
        with pytest.raises(PermissionError, match="not approved for public seeding"):
            upsert_catalog_asset(SimpleNamespace(supabase_url=endpoint), "publisher", asset,
                                 disposable_play_preview=opt_in)
