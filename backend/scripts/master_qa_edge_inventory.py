"""ECO-006 and DEC-020: who calls what. Reads this repository's source and the calls seen in synthetic journeys.

    python backend/scripts/master_qa_edge_inventory.py --observed docs/delivery/eco-006-observed-calls-2026-12-31.json \
        --output docs/delivery/eco-006-edge-inventory-2026-12-31.json

Each module, route, database function and background loop is one of:

* active: it ran in a synthetic journey.
* unknown: something in the app or a client can reach it, or nothing names it but a path built at run time still could.
* inactive: nothing in the app reaches it. Only tests or scripts do, or nobody.

"Inactive" never means "remove": retirement needs an owner's decision, and what real traffic uses isn't known here.
No network, database or credentials.
"""
from __future__ import annotations

import argparse
import ast
import collections
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEST = re.compile(r"(__tests__|/tests?/|\.test\.|\.spec\.|/e2e/|^e2e/|^scripts/|/scripts/)")
PLACE = re.compile(r"\{[^{}]*\}")


def parsed(source: str) -> ast.AST | None:
    try:
        return ast.parse(source)
    except SyntaxError:
        return None


def imports(source: str, module: str) -> set[str]:
    """The dotted names a Python file imports: inside functions too, and by name through import_module."""
    package = module.split(".")[:-1]
    found: set[str] = set()
    tree = parsed(source)
    if tree is None:
        return found
    if "import_module(" in source:
        text = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        found.update(t for t in text if t.startswith("app."))
        # f"app.services.{name}", with the names written elsewhere in the same file.
        found.update(f"{t}{name}" for t in text if t.startswith("app.") and t.endswith(".") for name in text if name.isidentifier())
        if "iter_modules(" in source:
            found.update(f"{t}.*" for t in text if t.startswith("app."))  # Every module in that package.
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = ".".join(package[: len(package) - node.level + 1]) if node.level else ""
            name = ".".join(p for p in (base, node.module or "") if p)
            found.add(name)
            found.update(f"{name}.{a.name}" for a in node.names)
    return found


def importers(sources: dict[str, str]) -> dict[str, set[str]]:
    """For each module, the files that import it. ``sources`` maps dotted module names to their text."""
    out: dict[str, set[str]] = {m: set() for m in sources}
    for module, text in sources.items():
        for name in imports(text, module):
            for used in [m for m in out if m.startswith(name[:-1])] if name.endswith(".*") else [name]:
                if used in out and used != module:
                    out[used].add(module)
    return out


def reached(start: set[str], used_by: dict[str, set[str]]) -> set[str]:
    """Every module an entry point can load. Importing a.b.c also loads a and a.b."""
    needs = collections.defaultdict(set)
    for module, users in used_by.items():
        for user in users:
            needs[user].add(module)
    seen, todo = set(), list(start)
    while todo:
        module = todo.pop()
        if module in seen or module not in used_by:
            continue
        seen.add(module)
        todo += needs[module]
        parts = module.split(".")
        todo += [".".join(parts[:i]) for i in range(1, len(parts))]
    return seen


DEPLOY = re.compile(r"(^|/)(Dockerfile[^/]*|entrypoint\.(py|sh)|Procfile|railway\.(json|toml)|[^/]+\.service)$")


def entry_points(apps: dict[str, str], deployed: dict[str, str]) -> set[str]:
    """Modules something outside the app starts: named or copied by a deployment file, or runnable by themselves."""
    text = "\n".join(deployed.values())
    started = {m for m in apps if re.search(rf"(?<![\w.]){re.escape(m)}(?![\w.])", text)}
    copied = {m for m in apps if f"{m.replace('.', '/')}.py" in text}
    # "python -m app.package" runs the package's __main__.
    package = {f"{m}.__main__" for m in started if f"{m}.__main__" in apps}
    alone = {m for m, source in apps.items() if m.endswith(".__main__") or re.search(r"^if __name__ == ", source, re.M)}
    named = {n for f, source in deployed.items() if f.endswith(".py") for n in imports(source, f)}
    return started | copied | package | alone | (named & set(apps))


def loops(sources: dict[str, str]) -> list[dict]:
    """Work the server starts by itself: tasks made in main.py or a worker, and those made by the start_ functions main.py calls."""
    main = "backend/app/main.py"
    defined = lambda f, name: re.search(rf"^\s*(?:async )?def {name}\(", sources[f], re.M)  # noqa: E731
    made = lambda text: sorted({n.split(".")[-1] for n in re.findall(r"create_task\(\s*([A-Za-z_.]+)\(", text)})  # noqa: E731
    out: dict[tuple[str, str | None], dict] = {}

    def add(name: str, started_in: str, by: str | None = None, home: str | None = None) -> None:
        home = home or next((f for f in sources if defined(f, name)), None)
        row = out.setdefault((name, home), {"loop": name, "started_in": started_in, "started_by": by, "defined_in": home})
        row["started_by"] = row["started_by"] or by

    for f in sources:
        if f == main or f.startswith("backend/app/workers/"):
            for name in made(sources[f]):
                add(name, f)
    for start in sorted(set(re.findall(r"\b(start_\w+)\(", sources.get(main, "")))):
        home = next((f for f in sources if defined(f, start)), None)
        if home is None:
            continue
        body = re.split(r"\n(?=(?:async )?def |class )", sources[home][defined(home, start).start():].lstrip("\n"), maxsplit=1)[0]
        for name in made(body) or [start]:  # A thread, or a helper that makes the task: known by its start function.
            add(name, main, start, home if defined(home, name) else None)
    return list(out.values())


def shape(path: str) -> tuple[str, ...]:
    path = re.sub(r"\$\{(?:[^{}]|\{[^{}]*\})*\}", "{}", path)
    return tuple(PLACE.sub("{}", re.split(r"[?#]", path)[0]).strip("/").split("/"))


def same_route(route: tuple[str, ...], used: tuple[str, ...]) -> bool:
    """A path written in a client, or seen in a request, that this route would answer."""
    if len(route) != len(used):
        return False
    fits = all(a == b or a == "{}" or b == "{}" or ("{}" in b and re.fullmatch(re.escape(b).replace(r"\{\}", ".+"), a))
               for a, b in zip(route, used))
    return fits and sum(a == b != "{}" for a, b in zip(route, used)) >= min(2, len(route))


def answers(route: str, seen: str) -> bool:
    """Would this route pattern answer this real request path?"""
    return re.fullmatch(re.sub(r"\\\{[^}]*\\\}", "[^/]+", re.escape(route.rstrip("/"))), seen.rstrip("/")) is not None


def label(observed: bool, reachable: bool) -> str:
    return "active" if observed else "unknown" if reachable else "inactive"


def build(root: Path, observed: dict) -> dict:
    files = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True).stdout.splitlines()
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()

    def read(name: str) -> str:
        return (root / name).read_text(encoding="utf-8-sig", errors="ignore")

    python = {f: read(f) for f in files if f.endswith(".py")}
    # Modules, and the names of whoever imports them.
    dotted = {f: f.removeprefix("backend/")[:-3].replace("/", ".").removesuffix(".__init__") for f in python if f.startswith("backend/app/")}
    used_by = importers({dotted[f]: python[f] for f in dotted})
    outside: dict[str, set[str]] = collections.defaultdict(set)
    for f, text in python.items():
        if f not in dotted:
            for name in imports(text, f.removesuffix(".py").replace("/", ".")):
                outside[name].add(f)
    entry = {"app.main"} | entry_points({m: python[f] for f, m in dotted.items()}, {f: read(f) for f in files if DEPLOY.search(f)})
    live = reached(entry, used_by)
    ran = observed["modules"]
    modules = []
    for f, m in sorted(dotted.items()):
        others = sorted(outside.get(m, ()))
        modules.append({"module": m, "class": label(m in ran, m in live), "seen_in": ran.get(m, []), "started_from_outside": m in entry,
                        "imported_by": sorted(used_by[m]), "tests": sum("/tests/" in o for o in others),
                        "scripts": [o for o in others if "/tests/" not in o]})
    # Routes, and the client files that name them.
    named: dict[tuple[str, ...], set[str]] = collections.defaultdict(set)
    for f in files:
        if re.search(r"\.(tsx?|jsx?|mjs|swift|kt|rs|dart)$", f) and not TEST.search(f):
            for m in re.finditer(r"[`\"'](?:\$\{[^}]*\})?(/(?:api|v1)/[^`\"'\s]*)", read(f)):
                named[shape(m[1])].add(f)
    listed = json.loads(read("docs/delivery/route-inventory.json"))
    seen_in: dict[tuple[str, str], set[str]] = collections.defaultdict(set)
    for key, journeys in observed["requests"].items():
        method, path = key.split(" ", 1)
        fits = [r for r in listed if r["method"] == method and answers(r["path"], path)]
        if fits:  # /runs/summary, not /runs/{run_id}
            best = min(fits, key=lambda r: len(PLACE.findall(r["path"])))
            seen_in[method, best["path"]].update(journeys)
    routes = []
    for r in listed:
        clients = set().union(*(v for k, v in named.items() if same_route(shape(r["path"]), k)))
        journeys = sorted(seen_in[r["method"], r["path"]])
        # A route is always reachable: anyone with permission can call it.
        routes.append({"method": r["method"], "path": r["path"], "class": label(bool(journeys), True), "seen_in": journeys, "named_by": sorted(clients)})
    # Database functions, from the migrations.
    sql = {f: read(f) for f in files if f.startswith("supabase/migrations/") and f.endswith(".sql")}
    made: dict[str, str] = {}
    for f, text in sql.items():
        for m in re.finditer(r"(?i)create\s+(?:or\s+replace\s+)?function\s+(?:\"?public\"?\.)?\"?([a-z_0-9]+)\"?\s*\(", text):
            made.setdefault(m[1].lower(), f)
    everything = " ".join(sql.values()).lower()
    triggers = set(re.findall(r"execute\s+(?:function|procedure)\s+(?:public\.)?([a-z_0-9]+)", everything))
    callers = {f: t for f, t in {**python, **{f: read(f) for f in files if re.search(r"\.tsx?$", f)}}.items() if not TEST.search(f)}
    functions = []
    for name, where in sorted(made.items()):
        code = sorted(f for f, t in callers.items() if re.search(rf"[\"'`]{name}[\"'`]", t))
        rest = re.sub(rf"(create\s+(or\s+replace\s+)?function|(grant|revoke)[^;]*on\s+function|alter\s+function|comment\s+on\s+function"
                      rf"|drop\s+function(\s+if\s+exists)?)\s+(public\.)?{name}\b", "", everything)
        inside = name in triggers or re.search(rf"\b{name}\s*\(", rest) is not None
        journeys = observed["database_functions"].get(name, [])
        functions.append({"function": name, "class": label(bool(journeys), bool(code) or inside), "seen_in": journeys, "defined_in": where,
                          "called_by": code, "used_inside_the_database": inside})
    # Work the API starts by itself.
    background = []
    for row in sorted(loops({f: python[f] for f in sorted(dotted)}), key=lambda x: x["loop"]):
        path = (row["defined_in"] or "").removeprefix("backend/")
        seen = sorted({j for fn, js in observed["functions"].items() if fn in (f"{path}::{row['loop']}", f"backend/{path}::{row['loop']}") for j in js})
        background.append({"loop": row.pop("loop"), "class": label(bool(seen), True), "seen_in": seen, **row})
    kinds = {"modules": modules, "routes": routes, "database_functions": functions, "background_loops": background}
    return {
        "schema_version": 2, "findings": ["ECO-006", "DEC-020"], "recorded_at": observed["recorded_at"], "source": head,
        "how": " ".join((__doc__ or "").split("Each module", 1)[1].split("No network")[0].join(["Each module", ""]).split()),
        "journeys": observed["journeys"], "certifies_whole_finding": False, "retirement_authorized": False,
        "counts": {k: dict(collections.Counter(x["class"] for x in v)) for k, v in kinds.items()},
        "not_read": sorted(f for f, text in python.items() if parsed(text) is None),
        "not_established": ["what real traffic uses"], **kinds,
    }


def write(record: dict, output: Path) -> None:
    """One row per line, so a change shows as the rows that changed."""
    lists = [k for k, v in record.items() if isinstance(v, list) and v and isinstance(v[0], dict) and k != "journeys"]
    parts = [json.dumps({k: v for k, v in record.items() if k not in lists}, indent=1)[:-2]]
    parts += [f' "{k}": [\n' + ",\n".join("  " + json.dumps(x) for x in record[k]) + "\n ]" for k in lists]
    output.write_text(",\n".join(parts) + "\n}\n")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--observed", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    record = build(ROOT, json.loads(args.observed.read_text()))
    write(record, args.output)
    print(json.dumps(record["counts"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
