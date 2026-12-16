#!/usr/bin/env python3
"""Inventory declared connector dependencies across repository catalogs. Read-only.

An optional live inventory must be a sanitized JSON export, never a credential
or database connection. Private item names, unknown vendor values and arbitrary
object keys are not emitted. This is route inventory, not activation or M1 proof.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.connectors.catalog_dependencies import declared_dependencies, normalize_dependency
from app.connectors.nango_registry import NANGO_CONNECTOR_REGISTRY, NANGO_FALLBACK_REGISTRY
from app.intelligence_packs.shared.auth_mode import (
    AuthMode, get_activation_gate, get_auth_mode,
)

_INTERNAL = frozenset({"platform", "webhook", "vapi"})
_GENERIC = frozenset({"fhir", "real_estate"})
_UNREVIEWED = frozenset({"brevo", "connectwise", "engagebay"})
_LIVE_KINDS = frozenset({"agents", "assets", "workflows", "packages", "plays"})


def native_routes(source: str) -> tuple[set[str], set[str]]:
    """Read the checked-in native UI declarations; fail if the contract drifts."""
    vendors = {normalize_dependency(x) for x in re.findall(r'vendorKey:\s*"([a-z0-9_]+)"', source)}
    oauth = re.search(r"export const OAUTH_VENDOR_KEYS\s*=\s*new Set\(\s*\[(.*?)\]\s*\)", source, re.S)
    if not vendors or not oauth:
        raise ValueError("native connector route declarations missing or changed")
    native_oauth = {normalize_dependency(x) for x in re.findall(r'"([a-z0-9_]+)"', oauth[1])}
    return vendors, native_oauth


def dependency_route(vendor: str, native: set[str], native_oauth: set[str], action_vendors: set[str]) -> dict[str, Any]:
    """Describe only checked-in routes; never assert grants or provider health."""
    spec = NANGO_CONNECTOR_REGISTRY.get(vendor)
    fallback = NANGO_FALLBACK_REGISTRY.get(vendor)
    auth_mode = get_auth_mode(vendor)
    activation_gate = get_activation_gate(vendor)
    if vendor in _INTERNAL:
        state = "internal_platform_not_external_connector"
    elif vendor in _GENERIC:
        state = "generic_adapter_requires_specific_provider_selection"
    elif auth_mode == AuthMode.GRAVITRE_MANAGED:
        state = "platform_knowledge_source_activation_unverified"
    elif vendor in native_oauth:
        # A fallback route is not an automatic migration of a healthy native account.
        state = "native_oauth_preserved_live_grant_unverified"
    elif spec and not spec.provider:
        state = "managed_provider_mapping_missing"
    elif spec and spec.auth_mode in {"OAUTH1", "OAUTH2"}:
        state = "managed_interactive_oauth_route_declared_activation_unverified"
    elif spec:
        state = "managed_noninteractive_or_specialized_auth_route_declared_activation_unverified"
    elif vendor in _UNREVIEWED:
        state = "existing_backend_no_reviewed_interactive_oauth_template"
    elif vendor in native:
        state = "existing_native_or_specialized_connector"
    elif vendor in action_vendors:
        state = "action_catalog_only_requires_provider_review"
    else:
        state = "missing_catalog_connector_requires_provider_review"
    return {
        "vendor": vendor, "state": state, "tenant_auth_mode": auth_mode.value,
        "activation_gate": activation_gate.value,
        "integration_id": spec.integration_id if spec else None,
        "provider": spec.provider if spec else None,
        "provider_auth_mode": spec.auth_mode if spec else None,
        "fallback_integration_id": fallback.integration_id if fallback else None,
        "fallback_provider": fallback.provider if fallback else None,
    }


def build_report(
    catalog: dict, assets: Any, packs: Any, platform_plays: Any, native_source: str,
    live: dict | None = None,
) -> dict:
    action_vendors = {normalize_dependency(vendor) for vendor in catalog}
    native, native_oauth = native_routes(native_source)
    known = (action_vendors | native | native_oauth | set(NANGO_CONNECTOR_REGISTRY)
             | set(NANGO_FALLBACK_REGISTRY) | _INTERNAL | _GENERIC | _UNREVIEWED)
    items = []

    def add(source: str, key: str, kind: str, payload: Any) -> None:
        private = source == "live_snapshot"
        refs = declared_dependencies(payload, action_vendors=action_vendors, redact_paths=private)
        unknown = sum(vendor not in known for vendor in refs) if private else 0
        if private:
            refs = {vendor: paths for vendor, paths in refs.items() if vendor in known}
        items.append({"source": source, "key": key, "kind": kind,
                      "connectors": sorted(refs), "references": refs,
                      "redacted_unknown_vendor_count": unknown})

    for asset in assets:
        add("marketplace_seed", asset.slug, asset.asset_type,
            {"required_connectors": asset.required_connectors, "config": asset.config})
    for pack in packs:
        add("outcome_manifest", pack.pack_id, "outcome_pack", pack.raw_config)
        for play in pack.raw_config.get("plays", []):
            add("outcome_manifest", play["key"], "play", play)
        for index, agent in enumerate(pack.raw_config.get("agents", [])):
            add("outcome_manifest", f"{pack.pack_id}:agent:{index+1}", "ai_agent", agent)
    for play in platform_plays:
        add("platform_play", play.key, "play", asdict(play))
    for vendor in catalog.values():
        for workflow in vendor.demo_workflows:
            add("connector_workflow", f"{vendor.vendor}:{workflow.id}", "workflow",
                workflow.to_dict(vendor=vendor.vendor))
    if live is not None:
        if not isinstance(live, dict):
            raise ValueError("live inventory must be a JSON object")
        for kind, rows in sorted(live.items()):
            if kind not in _LIVE_KINDS or not isinstance(rows, list):
                continue
            for index, row in enumerate(rows):
                if isinstance(row, dict):
                    add("live_snapshot", f"{kind}:{index+1}", kind, row)

    dependencies = []
    for vendor in sorted({v for item in items for v in item["connectors"]}):
        route = dependency_route(vendor, native, native_oauth, action_vendors)
        route["used_by"] = sorted(
            f"{item['source']}:{item['kind']}:{item['key']}"
            for item in items if vendor in item["connectors"]
        )
        dependencies.append(route)
    return {
        "scope": "declared_dependencies_not_inferred_recommendations_or_live_acceptance",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "counts": {"items": len(items), "sources": dict(Counter(i["source"] for i in items)),
                   "kinds": dict(Counter(i["kind"] for i in items)), "vendors": len(dependencies),
                   "redacted_unknown_live_vendors": sum(i["redacted_unknown_vendor_count"] for i in items)},
        "native_fallback_routes": {
            vendor: {"integration_id": spec.integration_id, "provider": spec.provider,
                     "auth_mode": spec.auth_mode}
            for vendor, spec in sorted(NANGO_FALLBACK_REGISTRY.items())
        },
        "dependencies": dependencies, "items": items,
    }


def audit(live: dict | None = None) -> dict:
    # Load the actual checked-in catalogs only when running the audit.
    from app.connectors.action_catalog.registry import get_vendor_catalog
    from app.marketplace.seed_catalog import list_catalog_assets
    from app.outcome_packs.registry import list_packs
    from app.plays.catalog import STATIC_PLAY_TEMPLATES

    return build_report(
        get_vendor_catalog(), list_catalog_assets(), list_packs(), STATIC_PLAY_TEMPLATES,
        (ROOT / "apps/web/lib/connectors.ts").read_text(), live,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-inventory", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = audit(json.loads(args.live_inventory.read_text()) if args.live_inventory else None)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report["counts"], indent=2))
