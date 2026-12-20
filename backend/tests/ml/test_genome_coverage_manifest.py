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
    ({"wiring": "maybe"}, "invalid wiring"),
    ({"wiring": "runtime", "audited_state": "dormant"}, "contradicts wiring"),
    ({"wiring": "unwired", "audited_state": "intentionally_gated"}, "contradicts wiring"),
    ({"wiring": "gated", "gate": "PASS", "audited_state": "functional",
      "influence_evidence": ["tests/ml/test_genome_coverage_manifest.py"], "learning_disposition": "non_learning"},
     "PASS requires runtime wiring"),
    ({"wiring_evidence": []}, "must cite at least one"),
    ({"wiring_evidence": ["tests/ml/test_genome_coverage_manifest.py:1"]}, "is not app/<file>.py:<line>"),
    ({"wiring_evidence": ["app/no_such_file.py:1"]}, "file not found"),
    ({"wiring_evidence": ["app/config.py:999999"]}, "line out of range"),
])
def test_each_rule_rejects_its_violation(manifest, patch, message):
    errors = mutate(manifest, lambda m: entry(m, "ml_catalog", "intent_classifier").update(patch))
    assert any(message in e for e in errors), errors


def test_stale_runtime_caller_fails(manifest):
    errors = mutate(manifest, lambda m: entry(m, "ml_catalog", "intent_classifier").update(
        runtime_callers=["app/config.py"]))
    assert any("no longer references it" in e for e in errors)


def test_every_blocking_entry_names_one_blocker_class(manifest):
    # Missing wiring, an intentional gate and missing evidence are reported separately.
    result = summary(manifest)
    assert sum(result["blockers"].values()) == len(result["blocking"])
    assert set(result["blockers"]) <= {"missing_wiring", "intentional_gate", "missing_evidence"}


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
_DYNAMIC_IMPORT_FILES: set[str] | None = None
_DYNAMIC_IMPORT_CALLS = {"import_module", "__import__", "find_spec"}

# Files under app/ whose import_module, __import__ or find_spec argument is not a
# string literal. Core reviewed each on 2026-12-20 (ledger 29d855a79): none can
# resolve to an architecture registry module. A new one fails the test below
# until it is reviewed and added here.
REVIEWED_DYNAMIC_IMPORT_FILES = frozenset({
    "app/marketplace/marketing_pack_agent_chaining_gaps.py",
    "app/marketplace/marketing_pack_audit_versioning_gaps.py",
    "app/marketplace/marketing_pack_batch_approval_gaps.py",
    "app/marketplace/marketing_pack_brand_knowledge_gaps.py",
    "app/marketplace/marketing_pack_feedback_loop_gaps.py",
    "app/marketplace/marketing_pack_mode_ab_decision.py",
    "app/marketplace/marketing_pack_pricing_gaps.py",
    "app/marketplace/marketing_pack_reusability_gaps.py",
    "app/marketplace/marketing_pack_usage_analytics_gaps.py",
    "app/outcome_packs/registry.py",
    "app/services/memory_source_liveness.py",
    "app/services/providers/anthropic_adapter.py",
    "app/services/providers/gemini_adapter.py",
    "app/services/providers/provider_tool_router.py",
})


def _resolve_from(rel: str, level: int, module: str | None) -> str | None:
    """Absolute module for ``from <level dots><module> import ...`` in file ``rel``."""
    parts = rel[: -len(".py")].split("/")
    package = parts[:-1]  # a module's package; for __init__.py, the package itself
    if level > 1:
        package = package[: len(package) - (level - 1)]
    if not package:
        return None
    return ".".join(package + ([module] if module else []))


def _import_index() -> dict[str, set[str]]:
    """Module name -> files under app/ that import it (absolute or relative), by AST, built once."""
    global _IMPORT_INDEX, _DYNAMIC_IMPORT_FILES
    if _IMPORT_INDEX is None:
        import ast
        from pathlib import Path

        app_dir = Path(__file__).resolve().parents[2] / "app"
        index: dict[str, set[str]] = {}
        dynamic: set[str] = set()
        for path in app_dir.rglob("*.py"):
            rel = str(path.relative_to(app_dir.parent))
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Call):
                    func = node.func
                    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
                    if name not in _DYNAMIC_IMPORT_CALLS or not node.args:
                        continue
                    arg = node.args[0]
                    if not (isinstance(arg, ast.Constant) and isinstance(arg.value, str)):
                        dynamic.add(rel)
                        continue
                    # A literal module name is an import like any other.
                    names = [arg.value]
                elif isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    base = node.module if node.level == 0 else _resolve_from(rel, node.level, node.module)
                    if not base:
                        continue
                    names = [base] + [f"{base}.{a.name}" for a in node.names]
                else:
                    continue
                for name in names:
                    parts = name.split(".")
                    for i in range(1, len(parts) + 1):
                        index.setdefault(".".join(parts[:i]), set()).add(rel)
        _IMPORT_INDEX, _DYNAMIC_IMPORT_FILES = index, dynamic
    return _IMPORT_INDEX


def test_every_non_literal_dynamic_import_in_app_has_been_reviewed():
    # The import scan cannot follow a computed module name; each such site must be
    # reviewed for whether it can load a capability source.
    _import_index()
    assert _DYNAMIC_IMPORT_FILES == REVIEWED_DYNAMIC_IMPORT_FILES


def test_relative_imports_resolve_to_absolute_modules():
    assert _resolve_from("app/services/x.py", 1, "rads_service") == "app.services.rads_service"
    assert _resolve_from("app/services/sub/__init__.py", 2, "rads_service") == "app.services.rads_service"
    assert _resolve_from("app/operators/y.py", 2, "services.digital_twin_service") == "app.services.digital_twin_service"
    assert _resolve_from("app/operators/y.py", 1, None) == "app.operators"

def _app_importers(module: str) -> set[str]:
    own = module.replace(".", "/") + ".py"
    return {f for f in _import_index().get(module, set()) if f != own}

def test_audited_state_agrees_with_whether_app_imports_the_source(manifest):
    # A capability whose source nothing in app/ imports cannot be reported as wired,
    # unverified, partial or functional.
    for e in manifest["capabilities"]:
        if e["source"] is None:
            continue
        importers = _app_importers(e["source"])
        label = f"{e['registry']}:{e['id']}"
        if e["audited_state"] == "dormant":
            # Imported is not executed: a callerless function or a discarded result is
            # dormant too. Dormant must still agree with the wiring finding.
            assert e["wiring"] == "unwired", f"{label} is dormant but wiring is {e['wiring']!r}"
        if not importers:
            assert e["wiring"] == "unwired" or e["audited_state"] == "intentionally_gated", label
        if not importers and e["audited_state"] != "dormant":
            assert e["audited_state"] in {"retired", "intentionally_gated"}, (
                f"{label}: nothing in app/ imports {e['source']}, audited_state {e['audited_state']!r}"
            )
