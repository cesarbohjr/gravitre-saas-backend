"""Offline planning only. Read the candidate checkout and actual push range. Never dispatch."""
import argparse
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[2]
SHARED = ".github/workflows/m1-unattended-adaptive.yml"
# Required job IDs. A separate MSP dispatch cannot replace the backend run's nested job.
JOBS = {
    "m1-unattended-adaptive": "signed-in-s2 signed-in-s1 compare",
    "m1-isolated-research-qualification": "qualification target-front",
    "m1-nexus-provenance": "attribution-and-provenance",
    "m1-nexus-saved-decision": "signed-replan",
    "m1-signed-goal-browser": "signed-goal",
    "m1-backend-sharded-health": "backend msp-stack complete-inventory",
    "msp-owner-create-qualification": "qualify",
    "m1-backend-static": "backend-static",
    "m1-backend-startup": "startup",
    "ch67-isolated-postgrest": "qualification",
    "m1-web-code-health": "web",
    "msp-browser-journey": "journey",
    "m1-consolidated-migration-qualification": "replay",
    "m1-voice-platform-isolated": "voice-core-nexus",
    "m1-goal-read-baseline": "paired-reads",
}
MATRICES = {
    "signed-in-s2": ("arm", "approve, crash, reject, update-approve, update-recover, update-dated"),
    "signed-in-s1": ("scenario", "clean, restart_reinstall"),
    "backend": ("shard", ", ".join(map(str, range(10)))),
}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip("\n")


def filters(source):
    # Accept only the two literal filter layouts used in these pinned workflows.
    header = source.split("\njobs:\n")[0]
    prefix = "\n  push:\n    branches: [development]\n    paths:"
    if header.count(prefix) != 1:
        raise ValueError("review development push configuration")
    block = re.split(r"\n(?=\S|  \S)", header.split(prefix)[1], maxsplit=1)[0]
    if re.fullmatch(r" \['[^']+'(?:, '[^']+')*\]", block.rstrip()):
        paths = block.rstrip()[3:-2].split("', '")
    else:
        paths = []
        for line in block.splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            match = re.fullmatch(r"      - '([^']+)'", line)
            if not match:
                raise ValueError("review workflow path syntax")
            paths.append(match[1])
    if not paths or any(re.search(r"[!+?\[\]\\]", p) for p in paths):
        raise ValueError("unsupported filter")
    return paths


def matches(pattern, path):
    glob = re.escape(pattern).replace(r"\*\*/", "(?:.*/)?").replace(r"\*\*", ".*")
    return re.fullmatch(glob.replace(r"\*", "[^/]*"), path) is not None


def plan(name, source, changed, sha):
    paths = filters(source)
    jobs = JOBS[name].split()
    declared = re.findall(r"^  ([\w-]+):$", source.split("\njobs:\n", 1)[1], re.M)
    backend = name == "m1-backend-sharded-health"
    if set(declared) != set(jobs + (["provider-sandbox"] if backend else [])):
        raise ValueError(f"review job inventory for {name}")
    if backend and "uses: ./.github/workflows/msp-owner-create-qualification.yml" not in source:
        raise ValueError("missing nested MSP")
    matrix = {}
    for job in jobs:
        if job in MATRICES:
            key, values = MATRICES[job]
            if f"        {key}: [{values}]\n" not in source:
                raise ValueError(f"review matrix for {job}")
            matrix[job] = {key: values.split(", ")}
    held = {}
    if name == "m1-unattended-adaptive":
        exclusions = re.findall(r"^          - arm: (.+)$", source, re.M)
        if exclusions != ["update-approve", "update-recover", "update-dated"] or "        exclude:\n" not in source:
            raise ValueError("review CRM hold matrix")
        held = {"update-approve": "held", "update-recover": "held", "update-dated": "depends on restart pair"}
        matrix["signed-in-s2"]["arm"] = [arm for arm in matrix["signed-in-s2"]["arm"] if arm not in held]
    if name == "m1-nexus-saved-decision":
        held = {"CRM comparison and preflight": "held"}
    # Capture upload names only. Download names do not establish a producer.
    uploads = []
    for section in source.split("uses: actions/upload-artifact@")[1:]:
        step = re.split(r"\n      - |\n  \S", section, maxsplit=1)[0]
        artifact = re.search(r"^          name: (.+)$", step, re.M)
        if not artifact:
            raise ValueError(f"review artifact for {name}")
        if name == "m1-unattended-adaptive" and artifact[1] == "m1-unattended-spine-summary":
            continue
        uploads.append(artifact[1].replace("$" + "{{ github.sha }}", sha))
    if not uploads and name != "m1-web-code-health":
        raise ValueError(f"missing upload for {name}")
    hits = None if changed is None else [p for p in paths if any(matches(p, f) for f in changed)]
    boundary = {
        "m1-nexus-saved-decision": "Signed replan and review controls only. CRM study held.",
        "m1-unattended-adaptive": "Five eligible journeys only. Full pair and spine unavailable.",
        "m1-backend-sharded-health": "Verify provider job remains deferred before any run",
        "msp-owner-create-qualification": "Use nested backend job, no duplicate dispatch",
        "m1-consolidated-migration-qualification": "Disposable replay only",
        "m1-voice-platform-isolated": "Synthetic only",
    }.get(name, "Check existing evidence first")
    return dict(workflow=f".github/workflows/{name}.yml", jobs=jobs, matrix=matrix,
                boundary=boundary, held=held,
                upload_names=uploads, require_job_logs=True, push_filters=paths,
                matched_filters=hits, shared_path=SHARED in paths,
                dispatch_declared="\n  workflow_dispatch:" in source,
                workflow_call="\n  workflow_call:" in source)


def manifest(sha, tree, before):
    if not all(re.fullmatch("[0-9a-f]{40}", value) for value in (sha, tree, before)):
        raise ValueError("full Git object IDs required")
    if git("rev-parse", "HEAD") != sha or git("rev-parse", "HEAD^{tree}") != tree:
        raise ValueError("candidate mismatch")
    changed = None
    if before != "0" * 40 and subprocess.run(["git", "merge-base", "--is-ancestor", before, sha], cwd=ROOT,
                      stderr=subprocess.DEVNULL).returncode == 0:
        files = git("diff", "--name-only", "-z", "--no-renames", before, sha).split("\0")[:-1]
        if len(files) <= 300:
            changed = files
    rows = [plan(name, git("show", f"{sha}:.github/workflows/{name}.yml"), changed, sha)
            for name in JOBS]
    return dict(repository="cesarbohjr/gravitre-saas-backend", branch="development",
                sha=sha, tree=tree, before=before, changed_count=None if changed is None else len(changed),
                status="PLAN_ONLY", workflows=rows, review=[
                    "Null matches mean unknown range or diff limit. Check actual runs even on a filter hit.",
                    "Require same SHA/tree, run and attempt per group, successful jobs, logs and artifacts.",
                    "Keep eight signed arms and both summaries together. Independent review still required.",
                    "Count MSP once under backend. Require ENGINEERING_QUALIFIED with all ten shards.",
                    "CRM comparison and UPDATE arms held. Require separate full evidence for certification.",
                    "No live providers, provider sandbox, device qualification or deployment.",
                ])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("sha", "tree", "before"):
        parser.add_argument("--" + flag, required=True)
    print(json.dumps(manifest(**vars(parser.parse_args())), indent=2))
