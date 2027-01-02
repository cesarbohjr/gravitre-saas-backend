"""Catalog listings for the Plays of code-defined Outcome Packs.

Each Play in these packs already carries its workflow steps in the pack manifest
(``app.outcome_packs``). Listing it as a ``play`` asset lets an owner install it
through the normal Marketplace route, which materializes and binds the workflow
(``_install_play_asset``) and starts the installation in OBSERVE. No new store:
these are catalog assets available for disposable qualification, not ordinary
public seeding before release approval.

The packs themselves are not listed: their certification is below the publish
level, and the Plays do not depend on the pack asset to install.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

PENDING_RELEASE_PACKS = ("growth-pipeline", "sales-pipeline")
# Single Plays of a pack whose others aren't listed on their own, each with the department it's listed under.
PENDING_RELEASE_PLAYS = {"customer-success": {"renewals_follow_up": "Customer Success", "deliveries_plan_earlier": "Operations"}}


def is_pending_release_play(slug: str) -> bool:
    """Reserved catalog namespaces stay out of ordinary marketplace publication."""
    return (any(slug.startswith(f"{pack_id}-play-") for pack_id in PENDING_RELEASE_PACKS)
            or any(slug == f"{pack_id}-play-{key}" for pack_id, keys in PENDING_RELEASE_PLAYS.items() for key in keys))


def _needs(play: dict[str, Any], listed: list[dict[str, Any]], *, single: bool) -> list[dict[str, Any]]:
    """The pack's apps, for one Play: what it can't work without is required, and another Play's optional app isn't named.
    A Play listed by itself needs only its own."""
    alone = {group[0] for group in play.get("required_connector_groups") or [] if len(group) == 1}
    return [{**app, "required": True} for app in deepcopy(listed) if (app["required"] and not single) or app["connectorType"] in alone]


def outcome_pack_play_assets() -> list[Any]:
    # Lazy imports avoid a seed_catalog import cycle.
    from app.marketplace.seed_catalog import CatalogAsset
    from app.outcome_packs import registry

    assets = []
    for pack_id in (*PENDING_RELEASE_PACKS, *PENDING_RELEASE_PLAYS):
        pack = registry.get_pack(pack_id)
        listing = pack.marketplace
        for play in pack.raw_config["plays"]:
            single = PENDING_RELEASE_PLAYS.get(pack_id)
            if single is not None and play["key"] not in single:
                continue
            assets.append(CatalogAsset(
                slug=f"{pack_id}-play-{play['key']}",
                title=str(play["name"]),
                description=str(play["description"]),
                asset_type="play",
                category="play",
                department=str((single or {}).get(play["key"]) or listing["department_label"]),
                tags=[*[t for t in listing["tags"] if t != "outcome-pack"], "play", "marketplace-3"],
                config=deepcopy(play),
                required_connectors=_needs(play, listing["required_connectors"], single=single is not None),
                business_outcome=str(play["outcome_events"][0]),
                use_case=str(play["description"]),
            ))
    return assets
