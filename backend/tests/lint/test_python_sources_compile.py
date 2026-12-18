"""Every Python source under the application and script trees must parse.

A file that does not parse cannot be imported, run or tested, and nothing else in the
suite notices a script that is never imported. ``KNOWN`` lists the files that were
already broken when this guard was added (code-health register CH-06); it may only
shrink. A file that is fixed must be removed from it, and no file may be added.
"""
from __future__ import annotations

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
ROOTS = ("backend/app", "backend/scripts", "scripts")
KNOWN = {
    "backend/scripts/retention_purge.py",
    "scripts/smoke-auth-expired-clarify-chip.py",
    "scripts/smoke-routing-trace-d-force.py",
}


def _unparseable() -> set[str]:
    broken: set[str] = set()
    for root in ROOTS:
        for path in sorted((REPO / root).rglob("*.py")):
            if "__pycache__" in path.parts or "node_modules" in path.parts:
                continue
            try:
                # utf-8-sig: the interpreter itself accepts a leading byte-order mark.
                ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
            except (SyntaxError, UnicodeDecodeError, ValueError):
                broken.add(path.relative_to(REPO).as_posix())
    return broken


def test_roots_exist_and_hold_sources():
    for root in ROOTS:
        assert any((REPO / root).rglob("*.py")), f"{root} holds no Python source; the guard would prove nothing"


def test_no_new_unparseable_source():
    assert _unparseable() - KNOWN == set()


def test_known_list_only_names_files_that_are_still_broken():
    """A fixed (or removed) file must leave the list, so the list cannot hide a later break."""
    assert KNOWN - _unparseable() == set()
