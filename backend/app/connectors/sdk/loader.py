"""Load partner connector packages from manifest.json."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.connectors.sdk.handlers import ToolExecutor
from app.connectors.sdk.manifest import ConnectorManifest, parse_manifest
from app.connectors.sdk.registry import (
    PartnerMeasurementIdentity, PartnerReadinessCheck, register_partner_connector,
)


def load_manifest_file(path: str | Path) -> ConnectorManifest:
    """Load and validate manifest.json from disk."""
    raw = Path(path).read_text(encoding="utf-8")
    data = json.loads(raw)
    return parse_manifest(data)


def register_from_manifest(
    manifest: ConnectorManifest | dict[str, Any],
    handlers: dict[str, ToolExecutor],
    *,
    readiness: PartnerReadinessCheck | None = None,
    measurement_identity: PartnerMeasurementIdentity | None = None,
    planner_bindings: dict[str, str] | None = None,
    internal_legacy: bool = False,
) -> ConnectorManifest:
    """Validate manifest; register trusted handlers, readiness and optional measurement identity."""
    parsed = manifest if isinstance(manifest, ConnectorManifest) else parse_manifest(manifest)
    register_partner_connector(parsed, handlers, readiness=readiness,
                               measurement_identity=measurement_identity, planner_bindings=planner_bindings,
                               internal_legacy=internal_legacy)
    return parsed


def load_partner_package(
    package_dir: str | Path,
    handlers: dict[str, ToolExecutor],
    *,
    readiness: PartnerReadinessCheck | None = None,
    measurement_identity: PartnerMeasurementIdentity | None = None,
    planner_bindings: dict[str, str] | None = None,
) -> ConnectorManifest:
    """Load manifest.json and register trusted handlers plus optional readiness and identity."""
    manifest_path = Path(package_dir) / "manifest.json"
    parsed = load_manifest_file(manifest_path)
    return register_from_manifest(parsed, handlers, readiness=readiness,
                                  measurement_identity=measurement_identity, planner_bindings=planner_bindings)
