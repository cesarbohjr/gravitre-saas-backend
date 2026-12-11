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
from pathlib import Path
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


WRITE_PERMISSIONS = {"admin", "maintain", "write"}


def gh(*args: str) -> Any:
    out = subprocess.run(["gh", "api", *args], check=True, capture_output=True, text=True).stdout
    return json.loads(out) if out.strip() else None


def gh_write(args: list[str], payload: str) -> Any:
    out = subprocess.run(["gh", "api", *args], input=payload, check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def validate_policy(policy: Any) -> dict[str, Any] | None:
    """The committed authorization policy, or None when it is missing or malformed (the run is then informational).
    Senders and the state record are identified by immutable numeric GitHub ids; logins are labels only."""
    try:
        senders = policy["authorized_senders"]
        record = policy["state_record"]
        ok = (
            isinstance(senders, list) and senders
            and all(type(s["id"]) is int and isinstance(s["login"], str) for s in senders)
            and type(record["comment_id"]) is int and type(record["owner_id"]) is int
        )
    except (TypeError, KeyError):
        return None
    return policy if ok else None


def load_policy() -> dict[str, Any] | None:
    try:
        return validate_policy(json.loads(Path(__file__).with_name("front_intake_policy.json").read_text()))
    except (OSError, ValueError):
        return None


POLICY = load_policy()


def all_comments() -> list[dict[str, Any]]:
    comments: list[dict[str, Any]] = []
    page = 1
    while True:  # page explicitly: --paginate can stop after the first page
        batch = gh(f"repos/{REPO}/issues/{ISSUE}/comments?per_page=100&page={page}")
        comments.extend(batch)
        if len(batch) < 100:
            return comments
        page += 1


_permission_cache: dict[str, bool] = {}


def has_write_access(login: str) -> bool:
    """Directive authority, checked with GitHub rather than read from the comment: the author must hold write,
    maintain or admin permission on the repository. Any error counts as not verified."""
    if login not in _permission_cache:
        try:
            perm = gh(f"repos/{REPO}/collaborators/{login}/permission")
            _permission_cache[login] = bool(perm) and (
                perm.get("permission") in WRITE_PERMISSIONS or perm.get("role_name") in WRITE_PERMISSIONS
            )
        except (subprocess.CalledProcessError, ValueError):
            _permission_cache[login] = False
    return _permission_cache[login]


def front_identity() -> dict[str, Any]:
    """The account this run is authenticated as ({login, id}). It must own the pinned state record."""
    me = gh("user")
    return {"login": me["login"], "id": me["id"]}


def first_line(body: str) -> str:
    return next((line for line in body.splitlines() if line.strip()), "")


def is_front_own(body: str) -> bool:
    return FRONT_AUTHORED in body or STATE_MARKER in body or bool(FRONT_OWN_HEAD.match(first_line(body)))


def read_state(comments: list[dict[str, Any]], policy: dict[str, Any] | None
               ) -> tuple[dict[str, Any] | None, dict[str, Any], list[str], str | None]:
    """The pinned state record: the comment whose id and author id match the policy and that carries STATE_MARKER.
    Any other comment carrying the marker is never read or edited; its URL is returned so the run can report it.
    Returns (record, state, impostors, error); error says why no record could be trusted."""
    pin = policy["state_record"] if policy else None
    impostors: list[str] = []
    found: dict[str, Any] | None = None
    error: str | None = None if pin else "no valid authorization policy"
    for c in comments:
        if pin and c["id"] == pin["comment_id"]:
            if c["user"]["id"] != pin["owner_id"]:
                error = f"pinned state record {c['id']} is written by user id {c['user']['id']}, not {pin['owner_id']}"
            elif STATE_MARKER not in c["body"]:
                error = f"pinned state record {c['id']} has no state marker"
            else:
                found = c
                continue
        if STATE_MARKER in c["body"]:
            impostors.append(c["html_url"])
    if pin and not found and not error:
        error = f"pinned state record {pin['comment_id']} not found"
    if not found:
        return None, {}, impostors, error
    m = re.search(r"```json\n(.*?)\n```", found["body"], re.DOTALL)
    return found, (json.loads(m.group(1)) if m else {}), impostors, None


def authorized_sender(user: dict[str, Any], policy: dict[str, Any] | None) -> bool:
    """An explicitly authorized Front sender (by immutable id) who still holds write access to the repository."""
    if not policy or not any(s["id"] == user.get("id") for s in policy["authorized_senders"]):
        return False
    return has_write_access(user["login"])


def scan() -> dict[str, Any]:
    comments = all_comments()
    policy = POLICY
    me = front_identity()
    state_comment, state, state_impostors, state_error = read_state(comments, policy)
    if state_comment and me["id"] != policy["state_record"]["owner_id"]:
        state_error = f"this run is authenticated as user id {me['id']}, not the state owner"
    # Unattended runs act only when the policy is valid, the pinned record is trusted and this run owns it.
    enforced = state_error is None
    acked: dict[str, str] = state.get("acked", {})  # directive comment id -> updated_at that was acknowledged
    last_seen = int(state.get("last_seen_comment_id", 0))

    pending, updated, unverified = [], [], []
    for c in comments:
        body = c["body"]
        if is_front_own(body) or not DIRECTIVE_HEAD.match(first_line(body)):
            continue
        key = str(c["id"])
        entry = {"id": c["id"], "url": c["html_url"], "created_at": c["created_at"], "updated_at": c["updated_at"],
                 "author": c["user"]["login"], "head": first_line(body)[:160]}
        if not enforced or not authorized_sender(c["user"], policy):
            # No verified authority (or no trusted state): informational only, never acknowledged or executed.
            if not enforced or c["id"] > last_seen:
                unverified.append(entry)
            continue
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
        "front_identity": me,
        "mode": "enforced" if enforced else "informational",
        "mode_reason": state_error,
        "pending_directives": pending,
        "unverified_directives": unverified,
        "state_impostors": state_impostors,
        "updated_directives": updated,
        "other_relevant_comments": other_new,
        "development_ci_failures": failed,
        "master_plan": {"ref": MASTER_PLAN_REF, "blob": plan_blob,
                        "changed": plan_blob is not None and plan_blob != state.get("master_plan_blob")},
        "latest_comment_id": max((c["id"] for c in comments), default=0),
        "latest_run_id": max((r["id"] for r in runs["workflow_runs"]), default=0),
        "needs_action": enforced and bool(pending or updated),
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
    """Edit the pinned state record in place. Never creates a record: if the pinned one is missing, written by
    another account, or this run is not its owner, nothing is written."""
    policy = POLICY
    existing, _, _, error = read_state(all_comments(), policy)
    if existing and front_identity()["id"] != policy["state_record"]["owner_id"]:
        error = "this run is not authenticated as the state owner"
    if error or not existing:
        sys.exit(f"state-put refused: {error}")
    with open(path) as f:
        state = json.load(f)
    payload = json.dumps({"body": render_state(state)})
    return gh_write(["-X", "PATCH", f"repos/{REPO}/issues/comments/{existing['id']}", "--input", "-"], payload)["html_url"]


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "scan":
        print(json.dumps(scan(), indent=1))
    elif len(sys.argv) == 3 and sys.argv[1] == "state-put":
        print(state_put(sys.argv[2]))
    else:
        sys.exit(__doc__)
