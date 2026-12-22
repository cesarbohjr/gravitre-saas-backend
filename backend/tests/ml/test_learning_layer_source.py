"""A registry entry must keep its own implementation when the manifest drifts."""
from app.learning_layer_registry import LEARNING_LAYER_REGISTRY
from app.ml.genome_coverage import load_manifest, validate


def test_learning_layer_rejects_swapped_existing_modules():
    keys = ("intelligence_evaluation_service", "platform_intelligence_dedup")
    entries = [row for row in load_manifest()["capabilities"]
               if row["registry"] == "learning_layer" and row["id"] in keys]
    assert len(entries) == 2 and {row["id"] for row in entries} == set(keys)
    declarations = {"learning_layer": {key: LEARNING_LAYER_REGISTRY[key]["status"] for key in keys}}
    subset = {"capabilities": entries}
    assert validate(subset, registries=declarations, tokens={}) == []
    first, second = entries
    assert first["source"] != second["source"]
    first["source"], second["source"] = second["source"], first["source"]
    errors = validate(subset, registries=declarations, tokens={})
    for key in keys:
        assert any(error.startswith(f"learning_layer:{key}: source drifted from registry")
                   for error in errors), errors
