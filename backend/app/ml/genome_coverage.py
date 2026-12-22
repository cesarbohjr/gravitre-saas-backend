"""NEXUS-DG-001 / NEXUS-LEARN-001 registry-to-adapter coverage manifest.

The manifest (genome_coverage_manifest.json) records, for every capability in the
three intelligence registries, what the audit has actually shown: source,
declared versus audited state, the decision adapter it reaches, the tests that
prove influence, its learning disposition and its gate status.

This module only reads and validates. It never invokes a model, changes a
registry, or promotes anything. A registry status of "live" or TRAINED is not
evidence; only the audited fields count toward the gate.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = Path(__file__).with_name("genome_coverage_manifest.json")

REGISTRIES = ("ml_catalog", "router_capability", "architecture_registry", "learning_layer", "orchestration")
AUDITED_STATES = frozenset({
    "functional", "partial", "dormant", "broken", "intentionally_gated", "retired", "unverified",
})
LEARNING_DISPOSITIONS = frozenset({"learner_update", "non_learning", "unverified"})
GATE_STATUSES = frozenset({"PASS", "FAIL", "BLOCKED", "NOT_APPLICABLE"})
# Whether a production entry point (app.main routes and lifespan schedulers) actually
# executes the capability. This separates the three reasons an entry can block:
# missing wiring, an intentional gate, or missing influence/outcome evidence.
WIRING = {"runtime": "missing_evidence", "gated": "intentional_gate", "unwired": "missing_wiring"}
WIRING_STATES = {  # audited_state values each wiring finding admits
    "runtime": {"functional", "partial", "unverified", "broken"},
    "gated": {"intentionally_gated", "partial", "unverified"},
    "unwired": {"dormant", "unverified", "retired"},
}
_CITATION = re.compile(r"^(app/[\w/.-]+\.py):(\d+)$")
REQUIRED_FIELDS = (
    "id", "registry", "declared_status", "source", "audited_state", "decision_adapter",
    "influence_evidence", "learning_disposition", "learner", "runtime_callers",
    "wiring", "wiring_evidence",
    "gate", "owner_approval", "rationale",
)


def load_manifest(path: Path = MANIFEST_PATH) -> dict[str, Any]:
    return json.loads(path.read_text())


def live_registries() -> dict[str, dict[str, str | None]]:
    """Declared status per capability, read from the registries themselves."""
    from app.ai_architecture_registry import AI_ARCHITECTURE_REGISTRY
    from app.learning_layer_registry import LEARNING_LAYER_REGISTRY
    from app.ml.model_catalog import GRAVITRE_ML_CATALOG
    from app.orchestration_registry import ORCHESTRATION_REGISTRY
    from app.services.intelligence_router import CAPABILITY_NAMES

    def plain(value: Any) -> str | None:
        return getattr(value, "value", value)

    return {
        "ml_catalog": {k: plain(v.get("status")) for k, v in GRAVITRE_ML_CATALOG.items()},
        "router_capability": {k: "declared" for k in CAPABILITY_NAMES},
        "architecture_registry": {k: plain(v.get("status")) for k, v in AI_ARCHITECTURE_REGISTRY.items()},
        "learning_layer": {k: plain(v.get("status")) for k, v in LEARNING_LAYER_REGISTRY.items()},
        "orchestration": {k: plain(v.get("status")) for k, v in ORCHESTRATION_REGISTRY.items()},
    }


def catalog_runtime_tokens() -> dict[str, tuple[str, ...]]:
    """Names a runtime caller of each catalog model may reference: key and class."""
    from app.ml.model_catalog import _MODEL_CLASS_MAP

    return {key: (key, getattr(cls, "__name__", key)) for key, cls in _MODEL_CLASS_MAP.items()}


def _module_path(module: str) -> Path:
    return BACKEND_ROOT / (module.replace(".", "/") + ".py")


def _exists(rel: str) -> bool:
    return (BACKEND_ROOT / rel).is_file()


def validate(
    manifest: dict[str, Any],
    registries: dict[str, dict[str, str | None]] | None = None,
    tokens: dict[str, tuple[str, ...]] | None = None,
) -> list[str]:
    """Return every violation; an empty list means the manifest is consistent."""
    registries = registries if registries is not None else live_registries()
    tokens = tokens if tokens is not None else catalog_runtime_tokens()
    errors: list[str] = []
    entries = manifest.get("capabilities")
    if not isinstance(entries, list):
        return ["manifest.capabilities must be a list"]

    seen: Counter[tuple[str, str]] = Counter()
    for entry in entries:
        label = f"{entry.get('registry')}:{entry.get('id')}"
        missing = [f for f in REQUIRED_FIELDS if f not in entry]
        if missing:
            errors.append(f"{label}: missing fields {missing}")
            continue
        registry, cap = entry["registry"], entry["id"]
        seen[(registry, cap)] += 1
        if registry not in REGISTRIES:
            errors.append(f"{label}: unknown registry")
            continue
        declared = registries[registry]
        if cap not in declared:
            errors.append(f"{label}: orphaned entry (not in registry)")
        elif entry["declared_status"] != declared[cap]:
            errors.append(f"{label}: declared_status {entry['declared_status']!r} drifted from registry {declared[cap]!r}")

        state, learning, gate = entry["audited_state"], entry["learning_disposition"], entry["gate"]
        if state not in AUDITED_STATES:
            errors.append(f"{label}: invalid audited_state {state!r}")
        if learning not in LEARNING_DISPOSITIONS:
            errors.append(f"{label}: invalid learning_disposition {learning!r}")
        if gate not in GATE_STATUSES:
            errors.append(f"{label}: invalid gate {gate!r}")
        if not isinstance(entry["rationale"], str) or not entry["rationale"].strip():
            errors.append(f"{label}: rationale required")

        source = entry["source"]
        if registry == "learning_layer" and source is not None:
            from app.learning_layer_registry import LEARNING_LAYER_REGISTRY

            expected = LEARNING_LAYER_REGISTRY.get(cap, {}).get("module")
            if expected is not None and source != expected:
                errors.append(f"{label}: source drifted from registry {expected!r} to {source!r}")
        if source is not None and not _module_path(source).is_file():
            errors.append(f"{label}: source module {source} not found")
        if source is None and state not in {"unverified", "retired"}:
            errors.append(f"{label}: no source module but audited_state {state!r}")

        evidence = entry["influence_evidence"]
        if not isinstance(evidence, list) or not all(isinstance(e, str) for e in evidence):
            errors.append(f"{label}: influence_evidence must be a list of test paths")
            evidence = []
        for path in evidence:
            if not _exists(path):
                errors.append(f"{label}: evidence {path} not found")

        if learning == "learner_update" and not (isinstance(entry["learner"], str) and _module_path(entry["learner"]).is_file()):
            errors.append(f"{label}: learner_update requires an existing learner module")

        if gate == "PASS":
            if state != "functional":
                errors.append(f"{label}: PASS requires audited_state functional")
            if not evidence:
                errors.append(f"{label}: PASS requires influence evidence")
            if learning == "unverified":
                errors.append(f"{label}: PASS requires a verified learning disposition")
        if gate == "NOT_APPLICABLE" and not entry["owner_approval"]:
            errors.append(f"{label}: NOT_APPLICABLE requires an owner-approved scope change reference")
        if state == "retired" and not entry["owner_approval"]:
            errors.append(f"{label}: retirement requires an owner-approved scope change reference")

        wiring, cited = entry["wiring"], entry["wiring_evidence"]
        if wiring not in WIRING:
            errors.append(f"{label}: invalid wiring {wiring!r}")
        elif state not in WIRING_STATES[wiring]:
            errors.append(f"{label}: audited_state {state!r} contradicts wiring {wiring!r}")
        if gate == "PASS" and wiring != "runtime":
            errors.append(f"{label}: PASS requires runtime wiring")
        if not isinstance(cited, list) or not cited:
            errors.append(f"{label}: wiring_evidence must cite at least one app/<file>.py:<line>")
            cited = []
        for citation in cited:
            found = _CITATION.match(citation) if isinstance(citation, str) else None
            if not found:
                errors.append(f"{label}: wiring citation {citation!r} is not app/<file>.py:<line>")
            elif not _exists(found[1]):
                errors.append(f"{label}: wiring citation {citation} file not found")
            elif not 1 <= int(found[2]) <= len((BACKEND_ROOT / found[1]).read_text().splitlines()):
                errors.append(f"{label}: wiring citation {citation} line out of range")

        callers = entry["runtime_callers"]
        if not isinstance(callers, list):
            errors.append(f"{label}: runtime_callers must be a list")
            callers = []
        names = tokens.get(cap, (cap,)) if registry == "ml_catalog" else ()
        for caller in callers:
            if not _exists(caller):
                errors.append(f"{label}: runtime caller {caller} not found")
            elif names and not re.search(r"\b(" + "|".join(map(re.escape, names)) + r")\b",
                                         (BACKEND_ROOT / caller).read_text()):
                errors.append(f"{label}: runtime caller {caller} no longer references it")

    for (registry, cap), count in seen.items():
        if count > 1:
            errors.append(f"{registry}:{cap}: duplicated entry")
    for registry, declared in registries.items():
        for cap in declared:
            if (registry, cap) not in seen:
                errors.append(f"{registry}:{cap}: unmapped capability")

    claimed = manifest.get("gate_closed")
    if claimed is not None and claimed != summary(manifest)["gate_closed"]:
        errors.append("gate_closed claim disagrees with entry statuses")
    return errors


def summary(manifest: dict[str, Any]) -> dict[str, Any]:
    entries = manifest.get("capabilities") or []
    gates = Counter(e.get("gate") for e in entries)
    states = Counter(e.get("audited_state") for e in entries)
    blockers = Counter(WIRING.get(e.get("wiring"), "unknown") for e in entries if e.get("gate") in {"FAIL", "BLOCKED"})
    return {
        "total": len(entries),
        "gates": dict(sorted(gates.items())),
        "audited_states": dict(sorted(states.items())),
        "blockers": dict(sorted(blockers.items())),
        "gate_closed": bool(entries) and all(e.get("gate") in {"PASS", "NOT_APPLICABLE"} for e in entries),
        "blocking": sorted(f"{e['registry']}:{e['id']}" for e in entries if e.get("gate") in {"FAIL", "BLOCKED"}),
    }
