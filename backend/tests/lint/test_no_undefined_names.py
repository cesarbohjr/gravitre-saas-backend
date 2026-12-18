"""Names read in an ``app`` module but bound nowhere in it may only go down (code-health gate).

Such a name is a crash waiting on one request path. This check uses only the standard library,
because no linter is a repository dependency. It is deliberately coarse: a name counts as bound
if anything in the module binds it, so it does not see a read in one function of a name bound
only in another, or a local read before its assignment. Those need a scope-aware linter; the
cases one reports today are listed in the consolidation ledger. This is a ratchet, not a clean
bill: the known cases are listed, and a new one fails the suite.
"""
from __future__ import annotations

import ast
import builtins
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"

# file -> undefined names still present. Remove an entry when the module is fixed.
KNOWN = {
    # Annotation-only name under postponed annotations; nothing reads it at runtime.
    "services/connector_parameter_inference.py": {"ConnectorActionPlan"},
    # Real runtime defect: the callback helper is called but defined and imported nowhere.
    "connectors/google_analytics_oauth.py": {"exchange_google_analytics_code"},
}


def _bound_names(tree: ast.AST) -> set[str]:
    bound: set[str] = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__package__", "__spec__",
                                            "__builtins__", "__class__", "__path__", "__loader__"}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(node.name)
            if not isinstance(node, ast.ClassDef):
                args = node.args
                for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]:
                    if arg is not None:
                        bound.add(arg.arg)
        elif isinstance(node, ast.Lambda):
            args = node.args
            for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]:
                if arg is not None:
                    bound.add(arg.arg)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            bound.add(node.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                bound.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, ast.ExceptHandler) and node.name:
            bound.add(node.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            bound.update(node.names)
        elif isinstance(node, ast.MatchAs) and node.name:
            bound.add(node.name)
        elif isinstance(node, ast.MatchStar) and node.name:
            bound.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            bound.add(node.rest)
        elif isinstance(node, (ast.TypeVar, ast.ParamSpec, ast.TypeVarTuple)):
            bound.add(node.name)
    return bound


def undefined_names(source: str) -> set[str]:
    """Names read somewhere in the module but bound nowhere in it."""
    tree = ast.parse(source)
    if any(isinstance(node, ast.ImportFrom) and any(alias.name == "*" for alias in node.names)
           for node in ast.walk(tree)):
        return set()
    bound = _bound_names(tree)
    return {node.id for node in ast.walk(tree)
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id not in bound}


def test_the_checker_sees_an_undefined_name_and_not_a_defined_one():
    assert undefined_names("def f():\n    return missing\n") == {"missing"}
    assert undefined_names("import os\n\ndef f(a, *b, c=1, **d):\n    return os, a, b, c, d\n") == set()


def test_no_new_undefined_name_in_app():
    found = {}
    for path in sorted(APP.rglob("*.py")):
        names = undefined_names(path.read_text())
        if names:
            found[path.relative_to(APP).as_posix()] = names
    assert found == KNOWN
