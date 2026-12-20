"""NEXUS-DG-001 blocking test: every audited capability is mapped, honestly.

Fails CI on an unmapped or orphaned capability, registry drift, a PASS without
evidence, a silent exception, or a gate reported closed while anything blocks.
"""
from __future__ import annotations

import copy

import pytest

from app.ml.genome_coverage import load_manifest, summary, validate
from app.services.intelligence_router import CAPABILITY_NAMES, CATALOG_CAPABILITIES


@pytest.fixture(scope="module")
def manifest():
    return load_manifest()


def entry(manifest, registry, cap):
    return next(e for e in manifest["capabilities"] if e["registry"] == registry and e["id"] == cap)


def test_manifest_covers_every_registry_capability_exactly(manifest):
    assert validate(manifest) == []


def test_catalog_adapters_match_the_router_semantic_mapping(manifest):
    for e in manifest["capabilities"]:
        if e["registry"] == "ml_catalog":
            expected = CATALOG_CAPABILITIES.get(e["id"])
            assert e["decision_adapter"] == (f"app.services.intelligence_router:{expected}" if expected else None), e["id"]
        if e["registry"] == "router_capability":
            assert e["id"] in CAPABILITY_NAMES
            assert e["decision_adapter"] == f"app.services.intelligence_router:{e['id']}"


def test_gate_is_not_closed_while_any_capability_blocks(manifest):
    result = summary(manifest)
    assert manifest["gate_closed"] is False
    assert result["gate_closed"] is (not result["blocking"])
    assert result["total"] == len(manifest["capabilities"])


def test_registry_status_is_never_counted_as_evidence(manifest):
    # Declared "live"/TRAINED entries with no audited evidence must not pass.
    for e in manifest["capabilities"]:
        if e["gate"] == "PASS":
            assert e["influence_evidence"] and e["audited_state"] == "functional"


def mutate(manifest, fn):
    m = copy.deepcopy(manifest)
    fn(m)
    return validate(m)


def test_unmapped_capability_fails(manifest):
    errors = mutate(manifest, lambda m: m["capabilities"].pop(0))
    assert any("unmapped capability" in e for e in errors)


def test_orphaned_and_duplicated_entries_fail(manifest):
    def orphan(m):
        e = copy.deepcopy(m["capabilities"][0])
        e["id"] = "invented_model"
        m["capabilities"].append(e)
    assert any("orphaned entry" in e for e in mutate(manifest, orphan))
    assert any("duplicated entry" in e for e in mutate(manifest, lambda m: m["capabilities"].append(copy.deepcopy(m["capabilities"][0]))))


def test_registry_drift_fails(manifest):
    errors = mutate(manifest, lambda m: entry(m, "ml_catalog", "intent_classifier").update(declared_status="planned"))
    assert any("drifted from registry" in e for e in errors)


@pytest.mark.parametrize("patch, message", [
    ({"gate": "PASS"}, "PASS requires audited_state functional"),
    ({"gate": "PASS", "audited_state": "functional"}, "PASS requires influence evidence"),
    ({"gate": "PASS", "audited_state": "functional", "influence_evidence": ["tests/ml/test_genome_coverage_manifest.py"]},
     "PASS requires a verified learning disposition"),
    ({"gate": "NOT_APPLICABLE"}, "NOT_APPLICABLE requires an owner-approved"),
    ({"audited_state": "retired"}, "retirement requires an owner-approved"),
    ({"influence_evidence": ["tests/does_not_exist.py"]}, "evidence tests/does_not_exist.py not found"),
    ({"learning_disposition": "learner_update"}, "learner_update requires an existing learner"),
    ({"source": "app.services.no_such_module"}, "source module app.services.no_such_module not found"),
    ({"rationale": " "}, "rationale required"),
    ({"audited_state": "certified"}, "invalid audited_state"),
])
def test_each_rule_rejects_its_violation(manifest, patch, message):
    errors = mutate(manifest, lambda m: entry(m, "ml_catalog", "intent_classifier").update(patch))
    assert any(message in e for e in errors), errors


def test_stale_runtime_caller_fails(manifest):
    errors = mutate(manifest, lambda m: entry(m, "ml_catalog", "intent_classifier").update(
        runtime_callers=["app/config.py"]))
    assert any("no longer references it" in e for e in errors)


def test_false_gate_closed_claim_fails(manifest):
    errors = mutate(manifest, lambda m: m.update(gate_closed=True))
    assert "gate_closed claim disagrees with entry statuses" in errors


def test_known_defects_stay_recorded(manifest):
    for model in ("agentic_planning", "world_model"):  # admission fixed; influence still unproven
        recorded = entry(manifest, "ml_catalog", model)
        assert recorded["gate"] == "BLOCKED" and "verified_outcome_admission" in recorded["rationale"]
    for registry in ("ml_catalog", "architecture_registry"):
        gated = entry(manifest, registry, "federated_learning")
        assert gated["audited_state"] == "intentionally_gated" and gated["gate"] == "BLOCKED"


_IMPORT_INDEX: dict[str, set[str]] | None = None


def _import_index() -> dict[str, set[str]]:
    """Module name -> files under app/ that import it (or a name from it), by AST, built once."""
    global _IMPORT_INDEX
    if _IMPORT_INDEX is None:
        import ast
        from pathlib import Path

        app_dir = Path(__file__).resolve().parents[2] / "app"
        index: dict[str, set[str]] = {}
        for path in app_dir.rglob("*.py"):
            rel = str(path.relative_to(app_dir.parent))
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                    names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
                else:
                    continue
                for name in names:
                    parts = name.split(".")
                    for i in range(1, len(parts) + 1):
                        index.setdefault(".".join(parts[:i]), set()).add(rel)
        _IMPORT_INDEX = index
    return _IMPORT_INDEX


def _app_importers(module: str) -> set[str]:
    own = module.replace(".", "/") + ".py"
    return {f for f in _import_index().get(module, set()) if f != own}

def test_audited_state_agrees_with_whether_app_imports_the_source(manifest):
    # Dormant means nothing in app/ imports the source module; a capability whose
    # source nothing imports cannot be reported as unverified, partial or functional.
    for e in manifest["capabilities"]:
        if e["source"] is None:
            continue
        importers = _app_importers(e["source"])
        label = f"{e['registry']}:{e['id']}"
        if e["audited_state"] == "dormant":
            assert not importers, f"{label} is dormant but imported by {sorted(importers)}"
        elif not importers:
            assert e["audited_state"] in {"retired", "intentionally_gated"}, (
                f"{label}: nothing in app/ imports {e['source']}, audited_state {e['audited_state']!r}"
            )
