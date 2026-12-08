#!/usr/bin/env python3
"""Read-only, reproducible NEXUS-LEARN-001 source crosswalk."""
from __future__ import annotations

import argparse
import ast
from collections import Counter, defaultdict
import importlib.util
import io
import json
from pathlib import Path, PurePosixPath
import subprocess
import tarfile

REGISTRIES = {
    "architecture": ("backend/app/ai_architecture_registry.py", "AI_ARCHITECTURE_REGISTRY"),
    "learning": ("backend/app/learning_layer_registry.py", "LEARNING_LAYER_REGISTRY"),
    "ml_catalog": ("backend/app/ml/model_catalog.py", "GRAVITRE_ML_CATALOG"),
    "orchestration": ("backend/app/orchestration_registry.py", "ORCHESTRATION_REGISTRY"),
    "patterns": ("backend/app/services/operational_intelligence_patterns.py", "OPERATIONAL_INTELLIGENCE_PATTERNS"),
}
PHASE_A = "80b660fcfbf4003ba3510e769c08af2b3cf3fa1a"
PHASE_A_PATH = "docs/audits/nexus-phase-a-registry-seed-20261203.json"
PHASE_A_BLOB = "40513748661cd8c1991da08c65ac8dadfb85b125"


def git(*args):
    return subprocess.check_output(["git", *args])


def load_tree(ref):
    nodes = {}
    failures = []
    archive = git("archive", "--format=tar.gz", ref, "backend/app")
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        for f in sorted(tar.getmembers(), key=lambda x: x.name):
            if f.isfile() and f.name.endswith(".py"):
                try:
                    nodes[f.name] = ast.parse(tar.extractfile(f).read(), filename=f.name)
                except SyntaxError as error:
                    failures.append({"file": f.name, "line": error.lineno})
    return nodes, failures


def literal_entries(tree, target):
    declarations = []
    for statement in tree.body:
        if isinstance(statement, ast.Assign):
            names = [n.id for n in statement.targets if isinstance(n, ast.Name)]
        elif isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
            names = [statement.target.id]
        else:
            continue
        if target in names and isinstance(statement.value, ast.Dict):
            declarations.append(statement.value)
    if len(declarations) != 1:
        raise ValueError(f"expected exactly one literal dictionary for {target}")
    values = {}
    for key, value in zip(declarations[0].keys, declarations[0].values, strict=True):
        if not isinstance(key, ast.Constant) or not isinstance(key.value, str) or key.value in values:
            raise ValueError(f"dynamic or duplicate key in {target}")
        values[key.value] = value
    return values


def module_name(path):
    rel = PurePosixPath(path).relative_to("backend").with_suffix("")
    parts = rel.parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def module_index(nodes):
    return {module_name(path): path for path in nodes}


def local_imports(tree, path):
    package = module_name(path)
    if not path.endswith("/__init__.py"):
        package = package.rpartition(".")[0]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, alias.asname or alias.name.split(".")[0], None, node.lineno
        elif isinstance(node, ast.ImportFrom):
            target = node.module or ""
            if node.level:
                try:
                    target = importlib.util.resolve_name("." * node.level + target, package)
                except ImportError:
                    continue
            for alias in node.names:
                yield target, alias.asname or alias.name, alias.name, node.lineno


def call_root(expr):
    while isinstance(expr, ast.Attribute):
        expr = expr.value
    return expr.id if isinstance(expr, ast.Name) else None


def references(nodes):
    index = module_index(nodes)
    refs = defaultdict(set)
    for path, tree in nodes.items():
        calls = defaultdict(list)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                calls[call_root(node.func)].append(node.lineno)
        for imported, alias, symbol, line in local_imports(tree, path):
            target = f"{imported}.{symbol}" if symbol and f"{imported}.{symbol}" in index else imported
            if target not in index or index[target] == path:
                continue
            refs[target].add((path, line, "module_import"))
            # Python local rebinding and dynamic dispatch are not resolved;
            # only direct imported symbols/explicit aliases get call hints.
            if symbol and symbol != "*" and target == imported:
                for call_line in calls[alias]:
                    refs[target].add((path, call_line, "imported_symbol_call_hint"))
    return refs


def metadata(node):
    if not isinstance(node, ast.Dict):
        return {}
    return {k.value: v for k, v in zip(node.keys, node.values, strict=True)
            if isinstance(k, ast.Constant) and isinstance(k.value, str)}


def value(node):
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return f"{node.value.id}.{node.attr}"
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError):
        return None


def load_historical_seed(seed_file: Path | None = None):
    if seed_file is None:
        try:
            data = subprocess.check_output(
                ["git", "show", f"{PHASE_A}:{PHASE_A_PATH}"],
                stderr=subprocess.PIPE,
            )
        except subprocess.CalledProcessError as error:
            raise ValueError(
                f"Historical seed unavailable; supply its exact bytes with --phase-a-seed "
                f"(source {PHASE_A}:{PHASE_A_PATH}, Git blob {PHASE_A_BLOB})"
            ) from error
    else:
        data = seed_file.read_bytes()
    digest = subprocess.check_output(["git", "hash-object", "--stdin"], input=data).decode().strip()
    if digest != PHASE_A_BLOB:
        raise ValueError(f"Historical seed blob mismatch: expected {PHASE_A_BLOB}, got {digest}")
    return json.loads(data)


def build(ref, seed_file: Path | None = None):
    sha = git("rev-parse", f"{ref}^{{commit}}").decode().strip()
    tree_id = git("rev-parse", f"{sha}^{{tree}}").decode().strip()
    seed = load_historical_seed(seed_file)
    baseline = seed["snapshots"]["nexus_draft"]["registries"]
    nodes, failures = load_tree(sha)
    refs = references(nodes)
    index = module_index(nodes)
    ml_file = REGISTRIES["ml_catalog"][0]
    factories = literal_entries(nodes[ml_file], "_MODEL_CLASS_MAP")
    ml_imports = {alias: target for target, alias, symbol, _ in local_imports(nodes[ml_file], ml_file) if symbol}
    rows = []
    for family, (path, registry) in REGISTRIES.items():
        current = literal_entries(nodes[path], registry)
        for key in sorted(current.keys() | baseline[family].keys()):
            item = current.get(key)
            data = metadata(item)
            modules = value(data.get("modules")) or ()
            if (module := value(data.get("module"))):
                modules = (*modules, module)
            strategy_factory = factories.get(key) if family == "ml_catalog" else None
            if isinstance(strategy_factory, ast.Name) and (factory_module := ml_imports.get(strategy_factory.id)):
                modules = (*modules, factory_module)
            modules = sorted(set(modules))
            evidence = []
            for module in modules:
                impl = index.get(module)
                hits = sorted(refs[module], key=lambda hit: (hit[2] != "imported_symbol_call_hint", hit[0], hit[1]))
                evidence.append({
                    "module": module, "file": impl,
                    "import_sites": sum(h[2] == "module_import" for h in hits),
                    "symbol_call_hints": sum(h[2] == "imported_symbol_call_hint" for h in hits),
                    "examples": [{"file": fil, "line": line, "kind": kind} for fil, line, kind in hits[:3]],
                })
            if item is None:
                status = "HISTORICAL_DECLARATION_NOT_FOUND"
            elif not modules:
                status = "NO_LITERAL_MODULE_BINDING"
            elif not all(e["file"] for e in evidence):
                status = "DECLARED_MODULE_MISSING_OR_UNPARSED"
            elif any(e["symbol_call_hints"] for e in evidence):
                status = "STATIC_SYMBOL_CALL_HINT"
            elif any(e["import_sites"] for e in evidence):
                status = "STATIC_IMPORT_ONLY"
            else:
                status = "NO_STATIC_IMPORT_FOUND"
            rows.append({
                "registry": family, "entry": key, "declaration_file": path,
                "declaration_line": item.lineno if item else None,
                "declared_status": value(data.get("status")), "static_status": status,
                "eligibility_hint": value(data.get("activation")) or value(data.get("min_data")),
                "fallback_hint": value(data.get("fallback")),
                "in_phase_a": key in baseline[family],
                "implementation_evidence": evidence,
                "runtime_influence": "UNVERIFIED", "deployment": "UNVERIFIED",
            })
    roots = defaultdict(list)
    for row in rows:
        for mod in row["implementation_evidence"]:
            roots[mod["module"]].append(f"{row['registry']}:{row['entry']}")
    return {
        "format": 1, "source_sha": sha, "source_tree": tree_id, "phase_a_seed_sha": PHASE_A, "phase_a_seed_blob": PHASE_A_BLOB,
        "scope": "Static evidence only; shared modules are not duplicate behavior.",
        "python_files_parsed": len(nodes), "parse_failures": failures,
        "counts": dict(sorted(Counter(r["static_status"] for r in rows).items())),
        "shared_module_groups": {k: v for k, v in sorted(roots.items()) if len(v) > 1},
        "entries": rows,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("ref", help="git commit/ref for exact static audit")
    p.add_argument(
        "--phase-a-seed", type=Path,
        help="read a portable copy of the pinned historical seed; verify Git blob before parsing",
    )
    args = p.parse_args()
    try:
        result = build(args.ref, args.phase_a_seed)
    except (OSError, ValueError) as error:
        p.exit(1, f"error: {error}\n")
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))


if __name__ == "__main__":
    main()
