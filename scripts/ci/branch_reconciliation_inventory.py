"""Structural branch inventory. Never deletes or declares semantic equivalence."""
from __future__ import annotations

import collections
import csv
import datetime
import json
from pathlib import Path
import subprocess


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args])


def value(*args: str) -> str:
    return git(*args).decode().strip()


def paths(a: str, b: str) -> set[bytes]:
    return set(filter(None, git("diff", "--no-renames", "--name-only", "-z", a, b).split(b"\0")))


def inventory():
    base = value("rev-parse", "refs/remotes/origin/development")
    base_tree = value("rev-parse", f"{base}^{{tree}}")
    refs = value("for-each-ref", "--format=%(refname) %(objectname)", "refs/remotes/origin").splitlines()
    cache = {}
    rows = []
    for ref, sha in (line.split(" ", 1) for line in refs):
        name = ref.removeprefix("refs/remotes/origin/")
        if name == "HEAD":
            continue
        if sha not in cache:
            tree = value("rev-parse", f"{sha}^{{tree}}")
            bases = subprocess.run(["git", "merge-base", "--all", base, sha], capture_output=True, check=False)
            if bases.returncode not in (0, 1):
                raise subprocess.CalledProcessError(bases.returncode, bases.args, bases.stdout, bases.stderr)
            mb = bases.stdout.decode().splitlines()
            if mb == [sha]:
                status, touched, differing = "ancestry_contained", 0, 0
            elif tree == base_tree:
                status, touched, differing = "tree_exact", None, 0
            elif len(mb) == 1:
                changed = paths(mb[0], sha)
                divergent = changed & paths(base, sha)
                status = "net_content_exact" if not divergent else "requires_semantic_review"
                touched, differing = len(changed), len(divergent)
            else:
                # Unrelated or multiple merge bases: never infer equivalence.
                status, touched, differing = "requires_semantic_review", None, None
            cache[sha] = dict(tree_sha=tree, merge_bases=";".join(mb), classification=status,
                              net_changed_paths=touched, divergent_changed_paths=differing)
        item = cache[sha].copy()
        if name == "development":
            if sha != base:
                raise RuntimeError("Development ref changed during census; rerun")
            item["classification"] = "baseline"
        rows.append(dict(branch=name, head_sha=sha, **item, deletion_authorized=False))
    if not rows or sum(row["branch"] == "development" for row in rows) != 1:
        raise RuntimeError("Incomplete development reference inventory")
    return base, base_tree, rows


def main():
    base, tree, rows = inventory()
    out = Path("branch-inventory")
    out.mkdir(exist_ok=True)
    counts = dict(collections.Counter(row["classification"] for row in rows))
    summary = dict(generated_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        development_sha=base, development_tree=tree, total=len(rows),
        distinct_heads=len({row["head_sha"] for row in rows}), counts=counts,
        notes=["Ancestry is historical reachability, not functionality preservation.",
               "Net content exact compares branch-touched final paths against development, not behavior.",
               "Review removed or overwritten functionality even for contained branches.",
               "Multiple/no merge base remains unresolved. No deletion is authorized."])
    with (out / "branches.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
