"""Every column the server names must be one a migration creates.

A query for a column that isn't there fails whole, and most callers read that as "nothing found": pages stay empty and
nobody is told. This reads the code and the migrations; it needs no database.
"""
from __future__ import annotations

import ast
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
APP = ROOT / "backend" / "app"
FILTERS = {"eq", "neq", "order", "is_", "in_", "gt", "gte", "lt", "lte", "like", "ilike"}
WRITES = {"insert", "update", "upsert"}

# Known and still open (docs/delivery/m1-gap-ledger.md). Take a line away when it's fixed; don't add one.
OPEN = {
    ("billing/seat_context.py", "agents", "department_id"),
    ("marketplace/support.py", "org_department_pack_installs", "status"),
    ("ml/retrieval_learning.py", "agent_memories", "status"),
    ("services/agent_memory_service.py", "agent_memory_promotion_audit", "created_at"),
    ("services/agent_selector.py", "connectors", "provider"),
    ("services/intelligence_evaluation_service.py", "agent_jobs", "agent_id"),
    ("workflows/execution_engine_runtime.py", "workflow_runs", "updated_at"),
    ("workflows/repository.py", "workflows", "version"),
}
# Asks on purpose whether the column is there.
PROBES = {("services/objective_member_selection.py", "play_runs", "selected_goal_revision")}


def migrated() -> dict[str, str]:
    """Each table's name, with all the text that could give it a column."""
    said: dict[str, str] = defaultdict(str)
    made = set()
    for path in sorted((ROOT / "supabase" / "migrations").glob("*.sql")):
        sql = re.sub(r"--[^\n]*", "", path.read_text(encoding="utf-8"))
        for m in re.finditer(r"CREATE\s+(?:TABLE|(?:OR\s+REPLACE\s+)?(?:MATERIALIZED\s+)?VIEW)\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:public\.)?\"?(\w+)\"?([^;]*);", sql, re.I):
            said[m[1]] += m[2]
            made.add(m[1])
        for m in re.finditer(r"ALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?(?:public\.)?\"?(\w+)\"?([^;]*);", sql, re.I):
            said[m[1]] += "".join(re.findall(r"(?:ADD|RENAME)\s[^,;]*", m[2], re.I))
    return {table: text for table, text in said.items() if table in made}  # Not one only altered "if it exists".


def columns(select: str) -> list[str]:
    """Plain column names; what comes from another table is left out."""
    flat = select
    while "(" in flat:
        flat, n = re.subn(r"[\w!:]*\([^()]*\)", "", flat)
        if not n:
            break
    names = [part.strip().split(":")[-1].split("->")[0] for part in flat.split(",")]
    return [name for name in names if re.fullmatch(r"[a-z_][a-z0-9_]*", name)]


def table_of(node: ast.AST) -> str | None:
    while isinstance(node, (ast.Call, ast.Attribute)):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "table":
                if isinstance(func.value, ast.Call) and getattr(func.value.func, "attr", "") == "schema":
                    return None  # Another schema's.
                return node.args[0].value if node.args and isinstance(node.args[0], ast.Constant) else None
            node = func
        else:
            node = node.value
    return None


def named() -> set[tuple[str, str, str]]:
    found = set()
    for path in APP.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.args):
                continue
            how, first = node.func.attr, node.args[0]
            if how == "select":
                names = [c for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str) for c in columns(a.value)]
            elif how in FILTERS and isinstance(first, ast.Constant) and isinstance(first.value, str):
                names = columns(first.value)
            elif how in WRITES and isinstance(first, ast.Dict):
                names = [k.value for k in first.keys if isinstance(k, ast.Constant)]
            else:
                continue
            table = table_of(node.func.value) if names else None
            if table:
                found |= {(str(path.relative_to(APP)), table, name) for name in names}
    return found


def test_every_named_column_is_one_a_migration_creates():
    tables, code = migrated(), named()
    assert len(tables) > 200 and len(code) > 5000  # It really read them.
    missing = {(f, t, c) for f, t, c in code if t in tables and not re.search(rf"\b{c}\b", tables[t])}
    assert missing - OPEN - PROBES == set()
    assert OPEN - missing == set(), "fixed: take these out of OPEN"


def test_it_notices_a_column_that_is_not_there():
    call = ast.parse('client.table("agents").select("id, title:purpose, made_up, teams!inner(also_made_up)")').body[0].value
    assert table_of(call.func.value) == "agents"
    assert columns(call.args[0].value) == ["id", "purpose", "made_up"]
    assert not re.search(r"\bmade_up\b", migrated()["agents"])
