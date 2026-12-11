#!/usr/bin/env python3
"""Claude Front intake for the engineering handoff issue (#638).

Read-only by default. It answers one question for the Claude run that calls it: what is new for Front since the
state recorded in the issue's Front execution-state comment?

  python3 scripts/front/front_intake.py scan            # JSON report on stdout, changes nothing
  python3 scripts/front/front_intake.py state-put FILE  # create or edit (in place) the one state comment from FILE

The state lives in a single comment on the issue, marked STATE_MARKER and edited in place, so it survives the end of
any session and every Front run reads the same record. Nothing here acknowledges, pushes or merges: the Claude run
does that, after reading the directives this reports. Uses the `gh` CLI (REST only).
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from typing import Any

REPO = "cesarbohjr/gravitre-saas-backend"
ISSUE = 638
STATE_MARKER = "<!-- front-execution-state v1 -->"
FRONT_AUTHORED = "<!-- front-authored -->"
MASTER_PLAN_REF = "feat/master-qa-tranche27-orchestration"
MASTER_PLAN_PATH = "docs/delivery/GRAVITRE_MASTER_PLAN.md"

# A comment is a Front directive when its first line names Claude Front, e.g. "### Claude Front · follow-up ...".
DIRECTIVE_HEAD = re.compile(r"^\s*#*\s*Claude Front\b", re.IGNORECASE)
# Front's own posts. Older ones predate FRONT_AUTHORED and are recognised by how they open.
FRONT_OWN_HEAD = re.compile(r"^\s*(Front ACK:|#*\s*Front (report|receipt|status|execution state)\b)", re.IGNORECASE)
# Other teams' comments that may change Front's work (interfaces, findings, CI): surfaced for reading, never acked.
RELEVANT = re.compile(r"\b(Front|FRONT-\d{3}|web|desktop|Voice|Nexus|Core\b.*(contract|interface|API)|Integration Lead)", re.IGNORECASE)


def gh(*args: str) -> Any:
    out = subprocess.run(["gh", "api", *args], check=True, capture_output=True, text=True).stdout
    return json.loads(out) if out.strip() else None


def all_comments() -> list[dict[str, Any]]:
    comments: list[dict[str, Any]] = []
    page = 1
    while True:  # page explicitly: --paginate can stop after the first page
        batch = gh(f"repos/{REPO}/issues/{ISSUE}/comments?per_page=100&page={page}")
        comments.extend(batch)
        if len(batch) < 100:
            return comments
        page += 1


def first_line(body: str) -> str:
    return next((line for line in body.splitlines() if line.strip()), "")


def is_front_own(body: str) -> bool:
    return FRONT_AUTHORED in body or STATE_MARKER in body or bool(FRONT_OWN_HEAD.match(first_line(body)))


def read_state(comments: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    for c in comments:
        if STATE_MARKER in c["body"]:
            m = re.search(r"```json\n(.*?)\n```", c["body"], re.DOTALL)
            return c, (json.loads(m.group(1)) if m else {})
    return None, {}


def scan() -> dict[str, Any]:
    comments = all_comments()
    state_comment, state = read_state(comments)
    acked: dict[str, str] = state.get("acked", {})  # directive comment id -> updated_at that was acknowledged
    last_seen = int(state.get("last_seen_comment_id", 0))

    pending, updated = [], []
    for c in comments:
        body = c["body"]
        if is_front_own(body) or not DIRECTIVE_HEAD.match(first_line(body)):
            continue
        key = str(c["id"])
        entry = {"id": c["id"], "url": c["html_url"], "created_at": c["created_at"], "updated_at": c["updated_at"],
                 "head": first_line(body)[:160]}
        if key not in acked:
            pending.append(entry)
        elif c["updated_at"] > acked[key]:
            updated.append(entry)

    other_new = [
        {"id": c["id"], "url": c["html_url"], "created_at": c["created_at"], "head": first_line(c["body"])[:160]}
        for c in comments
        if c["id"] > last_seen and not is_front_own(c["body"]) and not DIRECTIVE_HEAD.match(first_line(c["body"]))
        and RELEVANT.search(c["body"])
    ]

    dev = gh(f"repos/{REPO}/commits/development")
    runs = gh(f"repos/{REPO}/actions/runs?branch=development&per_page=20") or {"workflow_runs": []}
    failed = [
        {"id": r["id"], "name": r["name"], "head_sha": r["head_sha"], "url": r["html_url"], "conclusion": r["conclusion"]}
        for r in runs["workflow_runs"]
        if r["conclusion"] in ("failure", "timed_out", "startup_failure") and r["id"] > int(state.get("last_seen_run_id", 0))
    ]
    try:
        plan = gh(f"repos/{REPO}/contents/{MASTER_PLAN_PATH}?ref={MASTER_PLAN_REF}")
        plan_blob = plan["sha"]
    except subprocess.CalledProcessError:
        plan_blob = None

    return {
        "issue": ISSUE,
        "state_comment": state_comment["html_url"] if state_comment else None,
        "development": {"sha": dev["sha"], "changed": dev["sha"] != state.get("development_sha")},
        "pending_directives": pending,
        "updated_directives": updated,
        "other_relevant_comments": other_new,
        "development_ci_failures": failed,
        "master_plan": {"ref": MASTER_PLAN_REF, "blob": plan_blob,
                        "changed": plan_blob is not None and plan_blob != state.get("master_plan_blob")},
        "latest_comment_id": max((c["id"] for c in comments), default=0),
        "latest_run_id": max((r["id"] for r in runs["workflow_runs"]), default=0),
        "needs_action": bool(pending or updated),
        "state": state,
    }


def render_state(state: dict[str, Any]) -> str:
    rows = [
        ("Last acknowledged directive", state.get("last_acknowledged")),
        ("development SHA", state.get("development_sha")),
        ("Execution state", state.get("execution_state")),
        ("Active task", state.get("active_task")),
        ("Last verified commit", state.get("last_verified_commit")),
        ("Test evidence", state.get("test_evidence")),
        ("Blockers", state.get("blockers")),
        ("Next actionable task", state.get("next_task")),
    ]
    table = "\n".join(f"| {k} | {v if v is not None else '—'} |" for k, v in rows)
    return (
        f"{STATE_MARKER}\n### Front execution state\n\n"
        "Edited in place by Claude Front on each run; read by `scripts/front/front_intake.py`. Not a directive.\n\n"
        f"| Field | Value |\n|---|---|\n{table}\n\n"
        f"```json\n{json.dumps(state, indent=1, sort_keys=True)}\n```\n\n---\n_Generated by [Claude Code](https://claude.ai/code)_"
    )


def state_put(path: str) -> str:
    with open(path) as f:
        state = json.load(f)
    body = render_state(state)
    existing, _ = read_state(all_comments())
    payload = json.dumps({"body": body})
    if existing:
        args = ["-X", "PATCH", f"repos/{REPO}/issues/comments/{existing['id']}", "--input", "-"]
    else:
        args = ["-X", "POST", f"repos/{REPO}/issues/{ISSUE}/comments", "--input", "-"]
    out = subprocess.run(["gh", "api", *args], input=payload, check=True, capture_output=True, text=True).stdout
    return json.loads(out)["html_url"]


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "scan":
        print(json.dumps(scan(), indent=1))
    elif len(sys.argv) == 3 and sys.argv[1] == "state-put":
        print(state_put(sys.argv[2]))
    else:
        sys.exit(__doc__)
