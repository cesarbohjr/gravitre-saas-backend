"""Frozen measurement contract identity for future intervention comparisons."""
from __future__ import annotations

import hashlib
import json
from typing import Any

from app.outcome_packs.registry import get_recipe, metric_definition


def performance_contract_identity(contract: Any) -> str | None:
    if not isinstance(contract, dict) or not contract.get("definitionConfirmed") or contract.get("constraints"):
        return None
    # Organization-specific qualification rules are mutable independently of a
    # saved contract. Until a version is sealed, do not compare effectiveness.
    if contract.get("definitionSource") == "org":
        return None
    key = contract.get("metricKey")
    definition = metric_definition(key) if key else None
    if not definition or definition.get("unit") != contract.get("unit") or contract.get("unit") == "currency":
        return None
    fields = ("metricKey", "unit", "direction", "definition", "sourceSystem", "verificationRecipe",
              "definitionSource", "target", "environmentId")
    semantics = ("aggregation", "unit", "direction", "source_system", "source_record_type",
                 "verification_recipe", "numerator", "denominator")
    recipe = get_recipe(definition.get("verification_recipe")) if definition.get("verification_recipe") else None
    if not recipe:
        return None
    try:
        recipe_payload = recipe[1].model_dump(mode="json")
        for contribution in recipe_payload["contributions"]:
            if contribution.get("effective_date_field") is None:
                contribution.pop("effective_date_field", None)  # preserve historical identity for unchanged recipes
        return hashlib.sha256(json.dumps(
            [[contract.get(k) for k in fields], [definition.get(k) for k in semantics], recipe_payload],
            sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    except (ValueError, TypeError, OverflowError):
        return None
