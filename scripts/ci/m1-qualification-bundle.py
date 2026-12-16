#!/usr/bin/env python3
"""Prepare exact-candidate M1 pins outside the worktree. Never dispatch a workflow."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

SHA = re.compile(r"[0-9a-f]{40}")
LANES = (
    "backend-sharded-health", "common-code-health", "common-integration-smoke",
    "core-front-isolated", "nexus-attestation-isolated", "nexus-frozen-ranking",
    "s2-governed-write-isolated", "s2-isolated", "s2-research-isolated",
    "s2-unattended-approval", "s2-unattended-recovery", "voice-platform-isolated",
    "web-code-health", "focused-backend-repair",
)
REGISTERED = "docs/delivery/integration-m1-objective-journey/registered-target.json"
MSP = "scripts/ci/m1-msp-qualification-pin.txt"


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def read(repo, path):
    return subprocess.check_output(["git", "-C", str(repo), "show", f"HEAD:{path}"], text=True)


def replace_pin(source, key, value):
    result, count = re.subn(rf"(?m)^(\s*{key}: )[0-9a-f]{{40}}$", rf"\g<1>{value}", source)
    if count != 1:
        raise ValueError(f"{key}: expected one static pin, found {count}")
    return result


def build(harness, candidate_repo, commit, tree, out):
    if not all(SHA.fullmatch(pin) for pin in (commit, tree)):
        raise ValueError("exact lowercase commit and tree required")
    if git(candidate_repo, "rev-parse", f"{commit}^{{tree}}") != tree:
        raise ValueError("commit/tree mismatch")
    out = out.resolve()
    for repo in (harness, candidate_repo):
        root = Path(git(repo, "rev-parse", "--show-toplevel")).resolve()
        if out == root or root in out.parents:
            raise ValueError("output must not be in either Git worktree")
    files = {}
    for lane in LANES:
        path = f".github/workflows/m1-{lane}.yml"
        source = replace_pin(read(harness, path), "M1_CANDIDATE", commit)
        source = replace_pin(source, "M1_TREE", tree)
        if lane == "backend-sharded-health":
            old, new = "m1-backend-regression-shard.py", "m1-backend-regression-shard-v2.py"
            if source.count(old) != 3:
                raise ValueError("backend runner references drifted")
            read(harness, f"scripts/ci/{new}")
            source = source.replace(old, new)
        files[path] = source
    causal = ".github/workflows/m1-nexus-causal-proof.yml"
    files[causal] = replace_pin(replace_pin(read(harness, causal), "NEXUS_PRODUCT", commit), "NEXUS_TREE", tree)
    registered = json.loads(read(harness, REGISTERED))
    if set(registered) != {"candidate", "tree"}:
        raise ValueError("registered pin schema drifted")
    files[REGISTERED] = json.dumps({"candidate": commit, "tree": tree}, indent=2) + "\n"
    files[MSP] = f"commit={commit}\ntree={tree}\n"
    # Refuse partial or stale bundles; validate everything before creating output.
    out.mkdir(parents=True, exist_ok=False)
    for name, body in files.items():
        dest = out / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(body)
    manifest = {
        "candidate": commit, "tree": tree, "harnessCommit": git(harness, "rev-parse", "HEAD"),
        "status": "PREPARED_NOT_RUN", "launchAuthorized": False,
        "files": {name: hashlib.sha256(body.encode()).hexdigest() for name, body in sorted(files.items())},
        "notCoveredByRepinning": ["fresh matched historical Nexus evaluation",
                                  "positive signed-in won-revenue proof",
                                  "independent final acceptance review"],
        "oracle": "separate evidence-branch self-test; not product acceptance",
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--harness", type=Path, required=True)
    parser.add_argument("--candidate-repo", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--tree", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.harness, args.candidate_repo, args.commit, args.tree, args.out), indent=2))
